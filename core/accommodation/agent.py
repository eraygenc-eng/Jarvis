"""Hotel listing and follow-up actions. All mutable state is session local."""
from uuid import uuid4

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelFallbackMiddleware, before_model, wrap_model_call, wrap_tool_call,
)
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from core.browser_action_policy import current_observation_is_visible, filter_browser_action_tools
from core.browser_context import create_browser_context_middleware
from core.callbacks.timing import TimingCallback
from core.context import RequestContext
from core.conversation import CANCEL_HINT, cancel_message, is_cancel_request, is_continue_request
from core.live.middleware import LiveMiddleware
from core.live.sources import SourceUpdate
from core.live.task import cancellable, set_stage, stopped_by_user
from core.planning.action_executor import ActionExecutor
from core.planning.task_cancellation_middleware import TaskCancellationMiddleware
from core.planning.task_runtime import TaskCancelledError, TaskRuntime
from core.prompt_middleware import request_prompt
from core.research.comparison_state import SourceStatus
from core.research.progress_middleware import create_research_progress_middleware
from core.research.research_controller import ResearchController
from core.research.research_manager import extract_response_text
from core.research.research_state import ResearchState
from core.research.research_tools import create_research_tools
from core.research.source_planner import get_source_domain
from core.security.middleware import security_middleware
from core.tool_errors import interrupted_tool_call_middleware, tool_error_middleware

from .booking import finish_if_listed
from .planning import plan_listing
from .prompts import listing_prompt
from .state import HotelState
from .tabs import BookingTabs, requested_count


class HotelAgent:
    max_source_model_cycles = 35

    def __init__(self, llm, browser_tools=None, *, observation_store, browser_manager):
        self.llm = llm
        self.browser = browser_manager
        self.tools = list(browser_tools or [])
        self.observations = observation_store
        self.tabs = BookingTabs(self.browser)
        self.state: HotelState | None = None
        self.controller = None
        self._general = None
        self._use_general = False
        self._paused = False
        self.runtime = TaskRuntime()
        self.timing = TimingCallback()
        self.config = {"configurable": {"thread_id": str(uuid4())}, "callbacks": [self.timing]}
        self.graph = self._build_graph()
        self.executor = ActionExecutor(agent=self.graph, task_runtime=self.runtime)

    def get_active_research_controller(self):
        if self._use_general:
            return self._general.get_active_research_controller()
        if self.state is not None and not self.state.is_ready_to_return():
            return self.controller
        return None

    def _build_graph(self):
        # Listing only needs source tracking. Completion is based on the actual
        # results page, never on the model calling a completion tool.
        allowed = {"research_start_source", "research_status", "research_read_observation"}
        research_tools = [
            t for t in create_research_tools(
                get_state=lambda: self.state,
                observation_store=self.observations,
                get_controller=self.get_active_research_controller,
            ) if t.name in allowed
        ]

        @wrap_tool_call
        async def booking_tab_guard(request, handler):
            return await self.tabs.guard(request, handler)

        @before_model(can_jump_to=["end"])
        def hotel_completion_guard(state, runtime):
            if self.browser._waiting_for_human_verification:
                return {"jump_to": "end"}
            if not runtime.context.research_active:
                return None
            if not self._continue_listing():
                return {"jump_to": "end"}
            return None

        @wrap_model_call
        async def hotel_tool_filter(request, handler):
            tools = list(request.tools or [])
            if not request.runtime.context.research_active:
                tools = [t for t in tools if t.name not in allowed]
            visible = current_observation_is_visible(request.messages, self.observations)
            tools = filter_browser_action_tools(tools, current_observation_visible=visible)
            return await handler(request.override(tools=tools))

        return create_agent(
            model=self.llm.get_model(),
            tools=[*self.tools, *research_tools],
            context_schema=RequestContext,
            middleware=[
                request_prompt,
                tool_error_middleware,
                interrupted_tool_call_middleware,
                security_middleware,
                TaskCancellationMiddleware(self.runtime),
                LiveMiddleware(),
                booking_tab_guard,
                hotel_completion_guard,
                create_browser_context_middleware(self.observations),
                create_research_progress_middleware(lambda: self.state),
                hotel_tool_filter,
                ModelFallbackMiddleware(self.llm.get_fallback_model()),
            ],
            checkpointer=InMemorySaver(),
        )

    def _continue_listing(self):
        if finish_if_listed(self.state, self.observations) or self.state.is_ready_to_return():
            return False
        if not self.controller.start_step():
            return False
        active = self.state.get_researching_source_state()
        if active and not active.record_model_cycle(self.max_source_model_cycles):
            self.state.complete_source(active.source, SourceStatus.LIMIT_REACHED, "model_cycle_limit")
            return False
        return True

    def _context(self, task, prompt, interactive, research):
        return RequestContext(
            user_message=prompt, interactive=interactive, research_active=research,
            task_id=task.task_id, turn_id=task.turn_id,
        )

    async def _turn(self, task, context, text):
        return await self.executor.execute_agent_turn(
            task=task,
            messages=[{"role": "user", "content": text}],
            config=self.config,
            context=context,
        )

    async def _list(self, task, interactive):
        query = self.state.query
        set_stage("research", "Booking aramasını yapıyorum", request=query)
        context = self._context(task, query, interactive, True)
        source = self.state.get_source_state("Booking")
        for _ in range(21):
            if self.state.is_ready_to_return() or self.controller.should_stop():
                break
            before = (source.status, self.observations.current_observation_id)
            self.controller.reset_navigation_attempts()
            await self._turn(task, context, listing_prompt(query))
            if self.browser._waiting_for_human_verification:
                self._paused = True
                return "Tarayıcıdaki doğrulamayı tamamladıktan sonra 'devam' yazın."
            if self.state.is_ready_to_return() or finish_if_listed(self.state, self.observations):
                break
            if before == (source.status, self.observations.current_observation_id):
                self.controller.record_no_progress()
            else:
                self.controller.record_progress()

        if source.status == SourceStatus.COMPLETED and source.hotel_listing_observation_id:
            message = "Booking üzerinden otel sonuçlarını listeledim, efendim. Talimatınızı bekliyorum."
        else:
            message = "Booking sonuçlarını istediğiniz şehir, tarihler, kişi ve oda sayısıyla doğrulayamadım."
        await self.graph.aupdate_state(self.config, {"messages": [AIMessage(content=message)]})
        return message

    async def _open_tabs(self, task, prompt, limit, interactive):
        self.state = self.controller = None
        try:
            instructions = self.tabs.begin(task.task_id, limit)
        except ValueError as exc:
            return str(exc)
        context = self._context(task, prompt, interactive, False)
        result = await self._turn(task, context, prompt + instructions)
        if self.browser._waiting_for_human_verification:
            return "Tarayıcıdaki doğrulamayı tamamlayıp sekme isteğini tekrarlayın."
        body = extract_response_text(result["messages"][-1].content)
        return await self.tabs.finish(task.task_id, body)

    async def _general_search(self, prompt, interactive):
        # Preserve the project's general comparison flow for multi-site searches.
        # This agent belongs to this hotel browser only, never to the flight session.
        if self._general is None:
            from core.agent import JarvisAgent
            self._general = JarvisAgent(
                self.llm, self.tools,
                observation_store=self.observations, browser_manager=self.browser,
            )
        self._use_general = True
        self.state = self.controller = None
        return await self._general.run(prompt, interactive=interactive)

    def planned_sources(self):
        if self._use_general:
            return self._general.planned_sources()
        return list(self.state.planned_sources) if self.state is not None else []

    def update_sources(self, add, remove):
        """The Booking flow has one fixed website. Only the general search can change."""
        if self._use_general:
            return self._general.update_sources(add, remove)
        if self.state is None or self.state.is_ready_to_return():
            return None
        if [source for source in add if source != "Booking"]:
            return SourceUpdate(True, "", restart=True)
        return SourceUpdate(
            False, "Bu aramada yalnızca Booking var. Durdurmak için 'iptal' yaz."
            if remove else "Booking zaten listede.",
        )

    def is_waiting_for_user(self):
        if self._use_general:
            return self._general.is_waiting_for_user()
        return self._paused or bool(self.browser._waiting_for_human_verification)

    def _cancel(self):
        """Leave the verification page and forget the unfinished listing."""
        self.browser.abandon_human_verification()
        self._paused = False
        self.state = self.controller = None

    async def _dispatch(self, task, prompt, interactive):
        if is_cancel_request(prompt):
            if self._use_general:
                return await self._general_search(prompt, interactive)
            if (
                self._paused
                or self.browser._waiting_for_human_verification
                or (self.state is not None and not self.state.is_ready_to_return())
            ):
                self._cancel()
                return cancel_message(prompt)
        if self._use_general and self._general._research_paused_for_human:
            return await self._general_search(prompt, interactive)
        self._use_general = False
        if self.browser._waiting_for_human_verification or self._paused:
            if self._paused and not is_continue_request(prompt):
                return f"Tarayıcıdaki doğrulamayı tamamladıktan sonra 'devam' yazın. {CANCEL_HINT}"
            snapshot = await self.browser.capture_snapshot(mode="full")
            if snapshot.startswith(("OBSERVATION FAILED", "OBSERVATION NOT STORED")):
                return "Tarayıcı sayfasını doğrulayamadım. Lütfen tekrar deneyin."
            if self.browser._waiting_for_human_verification:
                return "Lütfen tarayıcıdaki doğrulamayı tamamlayın."
            if self._paused:
                self._paused = False
                return await self._list(task, interactive)

        count = requested_count(prompt)
        if count is not None:
            return await self._open_tabs(task, prompt, count, interactive)
        set_stage("work", "otel isteğini inceliyorum")
        plan = await cancellable(plan_listing(prompt, self.llm, self.config))
        if plan is None:
            return await self._general_search(prompt, interactive)
        self.observations.invalidate_current()
        self.state = plan
        self.controller = ResearchController(ResearchState(
            query=prompt,
            allowed_domains=get_source_domain("Booking"),
            max_steps=self.max_source_model_cycles + 10,
            max_no_progress=2,
        ))
        return await self._list(task, interactive)

    async def run(self, prompt: str, *, interactive: bool = True) -> str:
        self.timing.reset_request_stats()
        task = self.runtime.start_new_task()
        try:
            answer = await self._dispatch(task, prompt, interactive)
            self.runtime.ensure_current(task.task_id, task.turn_id)
            self.runtime.complete_task(task.task_id)
            return answer
        except TaskCancelledError:
            if stopped_by_user():
                self.runtime.cancel_active()
                self._cancel()
            return ""
        except BaseException:
            self.runtime.fail_task(task.task_id)
            raise
        finally:
            self.tabs.discard(task.task_id)
            if not self._use_general:
                self.timing.print_summary()
