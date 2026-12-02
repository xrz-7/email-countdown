#!/usr/bin/env bash
set -euo pipefail

APP_SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="/opt/email-countdown"
ENV_FILE="/etc/email-countdown.env"
SERVICE_USER="countdown"
PORT="8010"

if [[ "${EUID}" -ne 0 ]]; then
  echo "请用 root 运行：sudo bash deploy/install-alinux3.sh" >&2
  exit 1
fi

echo "==> 检查 Python 3.9+"
PYTHON_BIN=""
for candidate in python3.12 python3.11 python3.10 python3.9; do
  if command -v "${candidate}" >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v "${candidate}")"
    break
  fi
done
if [[ -z "${PYTHON_BIN}" ]]; then
  echo "==> 尝试安装 python3.11"
  dnf install -y python3.11 python3.11-pip || true
  if command -v python3.11 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3.11)"
  fi
fi
if [[ -z "${PYTHON_BIN}" ]]; then
  echo "找不到 Python 3.9+。请先执行：dnf install -y python3.11 python3.11-pip" >&2
  exit 1
fi

echo "==> 检查 Chromium/Chrome"
CHROME_BIN=""
for candidate in /usr/bin/chromium-browser /usr/bin/chromium /usr/bin/google-chrome /opt/google/chrome/chrome; do
  if [[ -x "${candidate}" ]]; then
    CHROME_BIN="${candidate}"
    break
  fi
done
if [[ -z "${CHROME_BIN}" ]]; then
  echo "==> 安装 Chromium（失败则改装 Google Chrome）"
  dnf install -y chromium || \
    dnf install -y https://dl.google.com/linux/direct/google-chrome-stable_current_x86_64.rpm
fi
for candidate in /usr/bin/chromium-browser /usr/bin/chromium /usr/bin/google-chrome /opt/google/chrome/chrome; do
  if [[ -x "${candidate}" ]]; then
    CHROME_BIN="${candidate}"
    break
  fi
done
if [[ -z "${CHROME_BIN}" ]]; then
  echo "Chromium 安装失败，请手动安装后重试。" >&2
  exit 1
fi

echo "==> 创建用户与目录"
if ! id -u "${SERVICE_USER}" >/dev/null 2>&1; then
  useradd --system --home-dir "${APP_DIR}" --shell /sbin/nologin "${SERVICE_USER}"
fi
mkdir -p "${APP_DIR}"

echo "==> 同步代码到 ${APP_DIR}"
if ! command -v rsync >/dev/null 2>&1; then
  dnf install -y rsync
fi
rsync -a --delete \
  --exclude '.venv' --exclude '.env' --exclude '__pycache__' --exclude 'tests' \
  "${APP_SRC}/" "${APP_DIR}/"
chown -R root:root "${APP_DIR}"
chmod -R a+rX "${APP_DIR}"

echo "==> 创建虚拟环境"
"${PYTHON_BIN}" -m venv "${APP_DIR}/.venv"
"${APP_DIR}/.venv/bin/pip" install --upgrade pip
"${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt"

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "==> 生成 ${ENV_FILE}"
  SECRET="$("${PYTHON_BIN}" -c 'import secrets; print(secrets.token_urlsafe(48))')"
  PREVIEW="$("${PYTHON_BIN}" -c 'import secrets; print(secrets.token_urlsafe(24))')"
  cat > "${ENV_FILE}" <<EOF
TIMER_SECRET=${SECRET}
PUBLIC_BASE_URL=https://img.maxmake.com
PREVIEW_KEY=${PREVIEW}
DEFAULT_TEMPLATE=bfcm
CACHE_SECONDS=20
CACHE_ENTRIES=300
EDGE_CACHE_SECONDS=0
RENDER_CONCURRENCY=4
MAX_WIDTH=1200
MAX_HEIGHT=800
GIF_MAX_FRAMES=20
ALLOWED_IMAGE_HOSTS=cdn.shopify.com,maxmake.com
CHROMIUM_EXECUTABLE=${CHROME_BIN}
DEFAULT_UTC_OFFSET=8
EOF
  chmod 600 "${ENV_FILE}"
fi

echo "==> 安装 systemd 服务"
install -m 644 "${APP_DIR}/deploy/email-countdown.service" /etc/systemd/system/email-countdown.service
systemctl daemon-reload
systemctl enable --now email-countdown

sleep 2
systemctl --no-pager --lines=20 status email-countdown || true
curl -fsS "http://127.0.0.1:${PORT}/healthz" && echo

echo
echo "完成。预览地址："
PREVIEW_KEY="$(grep '^PREVIEW_KEY=' "${ENV_FILE}" | cut -d= -f2-)"
echo "  http://127.0.0.1:${PORT}/preview?key=${PREVIEW_KEY}"
echo "公网访问前请配置 Nginx 反代和 HTTPS（参考 deploy/nginx-img.conf）。"
