#!/usr/bin/env python3
"""Verify /test endpoint behavior across environments."""

import os
import sys
import subprocess

def test_env(app_env, expect_test_endpoint, expected_status):
    env = os.environ.copy()
    env['APP_ENV'] = app_env
    env['JWT_SECRET_KEY'] = 'test-secret-key-at-least-32-characters-long-for-testing'

    if app_env in {"staging", "production"}:
        env['DATABASE_URL'] = 'postgresql+psycopg2://user:pass@localhost:5432/testdb?sslmode=require'
        env['FRONTEND_ORIGINS'] = 'https://app.example.com'
        env['REDIS_URL'] = 'rediss://localhost:6379/0'
    else:
        env['DATABASE_URL'] = 'sqlite:///./test.db'
        env['FRONTEND_ORIGINS'] = 'http://localhost:5173,http://127.0.0.1:5173'

    test_script = f'''
import os
os.environ.update({dict(env)})

from backend.app.main import app
from backend.tests.test_cookie_auth import ASGITestClient

client = ASGITestClient(app)
response = client.get("/test")
print("STATUS:" + str(response.status_code))
print("BODY:" + response.text)

openapi_response = client.get("/openapi.json")
if openapi_response.status_code == 200:
    import json
    openapi = openapi_response.json()
    paths = openapi.get("paths", {{}})
    has_test = "/test" in paths
    print("OPENAPI_HAS_TEST:" + str(has_test))
'''

    result = subprocess.run([sys.executable, "-c", test_script], capture_output=True, text=True, timeout=30, env=env)
    return result

# Test all environments
environments = [
    ("staging", False, 404),
    ("production", False, 404),
    ("development", True, 200),
    ("test", True, 200),
]

for app_env, expect_test, expected_status in environments:
    print(f"\n=== Testing {app_env} ===")
    result = test_env(app_env, expect_test, expected_status)
    print(f"Return code: {result.returncode}")
    print(f"STDOUT: {result.stdout}")
    if result.stderr:
        print(f"STDERR: {result.stderr}")

    if result.returncode != 0:
        print(f"FAIL: Subprocess failed for {app_env}")
        sys.exit(1)

    # Parse output
    stdout = result.stdout.strip()
    status_line = [l for l in stdout.split("\n") if l.startswith("STATUS:")]
    openapi_line = [l for l in stdout.split("\n") if l.startswith("OPENAPI_HAS_TEST:")]

    if not status_line:
        print(f"FAIL: No STATUS output for {app_env}")
        sys.exit(1)

    status = int(status_line[0].split(":")[1])
    if status != expected_status:
        print(f"FAIL: Wrong status for {app_env}: got {status}, expected {expected_status}")
        sys.exit(1)

    if openapi_line:
        has_test = openapi_line[0].split(":")[1].lower() == "true"
        if expect_test and not has_test:
            print(f"FAIL: /test should be in OpenAPI paths in {app_env}")
            sys.exit(1)
        elif not expect_test and has_test:
            print(f"FAIL: /test should NOT be in OpenAPI paths in {app_env}")
            sys.exit(1)

    print(f"PASS: {app_env} - status {status}, openapi_has_test={has_test if openapi_line else 'N/A'}")

print("\n=== ALL TESTS PASSED ===")