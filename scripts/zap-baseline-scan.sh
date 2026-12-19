#!/usr/bin/env bash
# OWASP ZAP Baseline Scan for SmartSpend AI
# Runs against LOCAL app only using official ZAP Docker image
# Reports saved to security/reports/

# Exit codes (custom mapping based on ZAP results):
# 0 = PASS (no alerts found)
# 1 = FAIL (at least one High-risk alert found)
# 2 = WARNINGS ONLY (only Low/Medium/Informational alerts)
# 3 = SCAN ERROR (scan failed to run)

set -euo pipefail

# Configuration
ZAP_IMAGE="zaproxy/zap-stable:latest"
REPORT_DIR="security/reports"
FRONTEND_URL="${FRONTEND_URL:-http://host.docker.internal:5173}"
BACKEND_URL="${BACKEND_URL:-http://host.docker.internal:8000}"
TARGET_URL="${TARGET_URL:-${FRONTEND_URL}}"
TIMESTAMP=$(date +"%Y%m%d-%H%M%S")
SAFE_TARGET=$(echo "${TARGET_URL}" | sed 's/[^a-zA-Z0-9]/_/g')
REPORT_FILE="${REPORT_DIR}/zap-baseline-${SAFE_TARGET}-${TIMESTAMP}.html"
JSON_REPORT_FILE="${REPORT_DIR}/zap-baseline-${SAFE_TARGET}-${TIMESTAMP}.json"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}=== SmartSpend AI OWASP ZAP Baseline Scan ===${NC}"
echo "Target: ${TARGET_URL}"
echo "Report directory: ${REPORT_DIR}"
echo "ZAP image: ${ZAP_IMAGE}"
echo ""

# Check if Docker is available
if ! command -v docker &> /dev/null; then
    echo -e "${RED}ERROR: Docker is not installed or not in PATH${NC}"
    echo "Please install Docker to run ZAP scans:"
    echo "  Linux:   https://docs.docker.com/engine/install/"
    echo "  Windows: https://docs.docker.com/desktop/install/windows-install/"
    echo "  macOS:   https://docs.docker.com/desktop/install/mac-install/"
    exit 3
fi

# Create report directory
mkdir -p "${REPORT_DIR}"

# Check if target is reachable
echo -e "${YELLOW}Checking target availability...${NC}"
if ! curl -s -f -o /dev/null --max-time 10 "${TARGET_URL}/health" 2>/dev/null; then
    echo -e "${YELLOW}WARNING: Target ${TARGET_URL} may not be running${NC}"
    echo "Make sure the frontend (port 5173) and backend (port 8000) are running locally."
    echo "Run this script after starting both services:"
    echo "  cd frontend && npm run dev"
    echo "  cd backend && uvicorn app.main:app --reload"
    read -p "Continue anyway? (y/N): " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        exit 3
    fi
fi

# Pull latest ZAP image
echo -e "${YELLOW}Pulling ZAP Docker image...${NC}"
docker pull "${ZAP_IMAGE}"

# Run ZAP baseline scan
echo -e "${GREEN}Running ZAP baseline scan against ${TARGET_URL}...${NC}"

# Use host.docker.internal to reach host machine from container
# On Linux, may need --add-host=host.docker.internal:host-gateway
DOCKER_HOST_FLAG=""
if [[ "$(uname)" == "Linux" ]]; then
    DOCKER_HOST_FLAG="--add-host=host.docker.internal:host-gateway"
fi

docker run --rm \
    ${DOCKER_HOST_FLAG} \
    -v "$(pwd)/${REPORT_DIR}:/zap/wrk/:rw" \
    -u "$(id -u):$(id -g)" \
    "${ZAP_IMAGE}" \
    zap-baseline.py \
    -t "${TARGET_URL}" \
    -r "$(basename "${REPORT_FILE}")" \
    -J "$(basename "${JSON_REPORT_FILE}")" \
    -d

SCAN_EXIT_CODE=$?

# Map ZAP exit codes to custom mapping:
# ZAP native: 0=no alerts, 1=alerts found, 2=scan error
# Custom: 0=pass (no alerts), 1=FAIL (High alerts), 2=warnings only, 3=scan error

# Determine final exit code by parsing JSON report
FINAL_EXIT_CODE=3  # default to scan error

if [[ -f "${JSON_REPORT_FILE}" ]]; then
    FINAL_EXIT_CODE=$(python3 -c "
import json, sys
try:
    with open('${JSON_REPORT_FILE}') as f:
        data = json.load(f)
    site = data.get('site', [{}])[0]
    alerts = site.get('alerts', [])
    
    if not alerts:
        print(0)  # PASS - no alerts
        sys.exit(0)
    
    # Check for High-risk alerts
    high_alerts = [a for a in alerts if a.get('riskdesc', '').startswith('High')]
    if high_alerts:
        print(1)  # FAIL - at least one High alert
        sys.exit(0)
    
    # Only Low/Medium/Informational
    print(2)  # WARNINGS ONLY
    sys.exit(0)
except Exception as e:
    print(3, file=sys.stderr)  # SCAN ERROR - couldn't parse
    sys.exit(0)
")
else
    # JSON report not found - check ZAP native exit code
    case ${SCAN_EXIT_CODE} in
        0) FINAL_EXIT_CODE=0 ;;  # No alerts
        1) FINAL_EXIT_CODE=2 ;;  # Alerts found but couldn't parse - assume warnings
        2) FINAL_EXIT_CODE=3 ;;  # Scan error
        *) FINAL_EXIT_CODE=3 ;;
    esac
fi

# Display results
echo ""
case ${FINAL_EXIT_CODE} in
    0)
        echo -e "${GREEN}ZAP baseline scan: PASS (no alerts found)${NC}"
        ;;
    1)
        echo -e "${RED}ZAP baseline scan: FAIL (High-risk alerts found)${NC}"
        ;;
    2)
        echo -e "${YELLOW}ZAP baseline scan: WARNINGS (Low/Medium/Informational alerts only)${NC}"
        ;;
    3)
        echo -e "${RED}ZAP baseline scan: SCAN ERROR${NC}"
        ;;
esac

echo ""
echo "Reports saved to:"
echo "  HTML: ${REPORT_FILE}"
echo "  JSON: ${JSON_REPORT_FILE}"
echo ""

# Display summary if JSON report exists
if [[ -f "${JSON_REPORT_FILE}" ]]; then
    echo -e "${YELLOW}Quick Summary:${NC}"
    python3 -c "
import json, sys
try:
    with open('${JSON_REPORT_FILE}') as f:
        data = json.load(f)
    site = data.get('site', [{}])[0]
    alerts = site.get('alerts', [])
    high = sum(1 for a in alerts if a.get('riskdesc', '').startswith('High'))
    medium = sum(1 for a in alerts if a.get('riskdesc', '').startswith('Medium'))
    low = sum(1 for a in alerts if a.get('riskdesc', '').startswith('Low'))
    info = sum(1 for a in alerts if a.get('riskdesc', '').startswith('Informational'))
    print(f'  High: {high}')
    print(f'  Medium: {medium}')
    print(f'  Low: {low}')
    print(f'  Informational: {info}')
    if high > 0:
        print('')
        print('High-risk findings:')
        for a in alerts:
            if a.get('riskdesc', '').startswith('High'):
                print(f'  - {a.get(\"name\", \"Unknown\")}: {a.get(\"url\", \"\")}')
except Exception as e:
    print(f'  Could not parse JSON report: {e}', file=sys.stderr)
"
fi

exit ${FINAL_EXIT_CODE}
