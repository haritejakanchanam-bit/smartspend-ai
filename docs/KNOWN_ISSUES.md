# Known Issues

This file documents tests that are intentionally skipped and other known limitations.

## Skipped Tests

### 1. test_custom_path_not_executable (tests/test_backup_database.py::TestFindTool::test_custom_path_not_executable)
**Reason:** File execute permissions work differently on Windows. The test creates a file without execute permissions and verifies `find_tool()` rejects it. On Windows, the concept of execute permissions doesn't apply the same way, so this test is skipped when `platform.system() == "Windows"`.

**Location:** `backend/tests/test_backup_database.py:128-142`

### 2. test_concurrent_alert_dispatch_postgres (tests/test_monitoring.py::MonitoringTests::test_concurrent_alert_dispatch_postgres)
**Reason:** This test verifies PostgreSQL advisory lock behavior for concurrent alert dispatch. It requires a real PostgreSQL database (uses `monitoring._is_postgresql()` check). In the test environment, SQLite is used, so the test is skipped with `self.skipTest("PostgreSQL not available in test environment")`.

**Location:** `backend/tests/test_monitoring.py:834-848`

### 3. test_recovery_notification_dispatch_postgres (tests/test_monitoring.py::MonitoringTests::test_recovery_notification_dispatch_postgres)
**Reason:** This test verifies recovery notification dispatch exactly once via PostgreSQL. It requires a real PostgreSQL database (uses `monitoring._is_postgresql()` check). In the test environment, SQLite is used, so the test is skipped with `self.skipTest("PostgreSQL not available in test environment")`.

**Location:** `backend/tests/test_monitoring.py:694-708`

## Action Required
- These tests should be run in CI against a real PostgreSQL database to ensure the PostgreSQL-specific code paths work correctly.
- The RLS integration tests (14 tests in test_rls_integration.py) also require PostgreSQL and currently fail in the local test environment.