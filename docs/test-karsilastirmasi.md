# Eski testlerin karşılaştırması

23 Aralık 2026 tarihinde Linux ve Python 3.12 ile aynı 25 test dosyası iki proje kopyasında çalıştırıldı. Referans kopyadaki 127 dosyanın tamamı d356374 Git ağacındaki kimliklerle doğrulandı. Masaüstü erişimi gerektiren pyautogui içe aktarımı bu testlerde taklit edildi. Veritabanı, gerçek tarayıcı ve ücretli model gerektiren senaryolar çalıştırılmadı.

| Sürüm | Geçen | Başarısız | Toplam |
| --- | --- | --- | --- |
| d356374 | 178 | 13 | 191 |
| Jarvis Modüler | 178 | 13 | 191 |

İki çalıştırmada aşağıdaki testler aynı hataları verdi. Uçuş davranışını sabit tutmak için kaynak koddaki mevcut sorunlar bu ayrım sırasında değiştirilmedi.

| Test dosyası | Test |
| --- | --- |
| test_source_clarification.py | test_source_clarification_response_restores_original_request |
| test_source_clarification.py | test_source_clarification_stops_before_agent_execution |
| test_route_extractor.py | test_space_separated_route |
| test_browser_auto_observation.py | test_click_auto_observes_with_active_focus |
| test_browser_auto_observation.py | test_click_does_not_auto_observe_without_focus |
| test_browser_auto_observation.py | test_failed_click_does_not_auto_observe |
| test_browser_interruption.py | test_safe_cookie_action_clicks_expected_ref |
| test_browser_interruption.py | test_captcha_is_never_clicked |
| test_browser_interruption.py | test_failed_popup_click_does_not_report_success |
| test_browser_interruptions.py | test_page_changing_action_is_blocked_during_captcha |
| test_browser_snapshot_mode.py | test_auto_observation_keeps_last_snapshot_mode |
| test_browser_snapshot_mode.py | test_browser_type_triggers_auto_observation |
| test_research_workflow.py | test_page_changing_action_refreshes_snapshot_automatically |

26 Aralık 2026 güncellemesi: Hedefi boş tıklama hatası düzeltildi ve bu listedeki 6 test artık geçiyor. Boşlukla ayrılan rota testi de düzeldi. Kalan 6 test: test_source_clarification.py (2), test_browser_interruption.py (3) ve test_browser_type_triggers_auto_observation.

## Yeni modül testleri

Bu sayıların dışında, yeni tests/test_modular.py dosyasındaki 16 testin tamamı geçti. Gerçek ajan akışı için sabit model yanıtları ve örnek tarayıcı içerikleri kullanıldı. Bu testler canlı site erişiminin kanıtı değildir.

## Karşılaştırmada çalıştırılan dosyalar

- tests/test_flight_research.py
- tests/test_source_selection.py
- tests/test_source_clarification.py
- tests/test_route_extractor.py
- tests/test_browser_action_policy.py
- tests/test_browser_auto_observation.py
- tests/test_browser_context.py
- tests/test_browser_interruption.py
- tests/test_browser_interruptions.py
- tests/test_browser_research_controller.py
- tests/test_browser_snapshot_mode.py
- tests/test_browser_source_guard.py
- tests/test_evidence.py
- tests/test_evidence_focus.py
- tests/test_final_verification_isolation.py
- tests/test_human_verification_resume.py
- tests/test_interactive_snapshot_priority.py
- tests/test_research_progress.py
- tests/test_research_progress_middleware.py
- tests/test_research_workflow.py
- tests/test_task_cancellation_integration.py
- tests/test_task_cancellation_middleware.py
- tests/test_task_runtime.py
- tests/test_action_executor.py
- tests/test_verification_retry_guard.py
