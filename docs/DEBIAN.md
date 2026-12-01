# Debian 部署與驗證

適用 Debian 12／13 的單機 Python 後端；建議 Python 3.11 以上。本次沒有連線 Debian 主機，以下設定尚未在 Debian 實機執行。

## 安裝

將專案原始碼複製到 `/opt/taipei-shelter`，**不要複製 macOS 的 `.venv`、`.local`、`__pycache__` 或測試憑證**。用新資料目錄啟動。

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip nginx curl
sudo useradd --system --home /var/lib/taipei-shelter --shell /usr/sbin/nologin anxing
sudo install -d -o root -g root /opt/taipei-shelter
sudo install -d -o anxing -g anxing -m 700 /var/lib/taipei-shelter
# 將原始碼複製到 /opt/taipei-shelter 後：
cd /opt/taipei-shelter
sudo python3 -m venv .venv
sudo .venv/bin/python -m pip install -r requirements.txt
sudo cp deploy/taipei-shelter.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now taipei-shelter
sudo systemctl status taipei-shelter --no-pager
curl --fail http://127.0.0.1:8765/api/health
# App 用的新版 API（/api/v1）：資料庫與 data/public 快照都可讀時回 200，否則 503
curl --fail http://127.0.0.1:8765/api/v1/health
```

**必須完整複製 `data/public/`**，內含官方名冊、無障礙標記與壓縮 OSM 路網；不需要在 Debian 首次啟動時下載圖磚或 Overpass。首次導航會延遲載入約161478節點／221520路段，請為 Python 程序預留至少1GB RAM，實際用量依執行環境而異。圖磚由瀏覽器以HTTPS向OSM載入。

驗證公開資料：

```bash
curl --fail http://127.0.0.1:8765/api/public/sources
curl --fail 'http://127.0.0.1:8765/api/public/catalog?kind=earthquake&district=%E5%A4%A7%E5%AE%89%E5%8D%80'
```

資料更新請在副本執行 `scripts/sync_public_data.py` 與建置、測試後再替換整個快照；替換後重新啟動服務，避免混用不同版本的名冊與路網。詳見 `PUBLIC_DATA.md`。

演練進行中請保留原有的 `data/public/`，等演練結束再替換。演練開始後固定名冊及路網版本，若部署載入的版本不符，`GET /api/v1/shelters` 和 `POST /api/v1/routes` 會回 503，`details` 列出演練指定與目前載入的版本。

`StateDirectory` 與 `ReadWritePaths` 只允許服務寫入 `/var/lib/taipei-shelter`。服務以 `anxing` 執行，程式碼由 root 管理，金鑰自動產生於資料目錄，不需硬編碼。

管理金鑰：

```bash
sudo -u anxing env SHELTER_DATA_DIR=/var/lib/taipei-shelter \
  /opt/taipei-shelter/.venv/bin/python -m app.cli admin-token
```

## App 的 Google 登入與首位管理員

在 `/etc/taipei-shelter.env` 設定 `SHELTER_GOOGLE_CLIENT_IDS`，填入後端允許的 OAuth Client ID。多個 ID 用逗號分隔。修改後重啟服務。未設定時，格式有效的 `POST /api/v1/auth/google` 請求會收到 HTTP 503 `SERVICE_UNAVAILABLE`。

部署人員先核實首位管理員的 Google `sub`，再執行 `python -m app.cli v1-grant-admin <google-sub>`。從專案目錄以服務帳號執行下列命令，並將範例中的 `<google-sub>` 換成已核實的值。命令會寫入與服務相同的 SQLite 資料庫。

```bash
cd /opt/taipei-shelter
sudo -u anxing env SHELTER_DATA_DIR=/var/lib/taipei-shelter \
  /opt/taipei-shelter/.venv/bin/python -m app.cli v1-grant-admin '<google-sub>'
```

## 建立 App 測試演練

下列日期和時間為虛構範例。起訖使用 UTC 並以 `Z` 結尾。以服務帳號及服務使用的資料目錄執行 `v1-drill-event`；若服務另設 `SHELTER_PUBLIC_DATA_DIR`，命令也要指定同一快照目錄。

```bash
cd /opt/taipei-shelter
sudo -u anxing env SHELTER_DATA_DIR=/var/lib/taipei-shelter \
  /opt/taipei-shelter/.venv/bin/python -m app.cli v1-drill-event \
  --title '測試用避難演練' \
  --starts-at '2030-01-10T01:30:00Z' \
  --ends-at '2030-01-10T05:00:00Z' \
  --district 大安區
```

可重複指定 `--district`，或改用可重複的 `--shelter-id` 選名冊場所。命令會輸出演練 ID。演練期間可用 App 工作階段查詢 `GET /api/v1/events/active`。事件結束滿 24 小時後，下一次執行下方的 `prune` 會清除路線詳細內容及相關重送資料。

## 氣象署同步與 Email

本機及測試環境預設關閉背景工作。部署時可在服務的環境設定啟用。服務帳號須可讀取指定的 CWA 與 SMTP 設定檔。請將憑證和 SMTP 帳密放在受限檔案或部署端的密鑰管理服務。

| 環境變數 | 用途 |
|---|---|
| `SHELTER_BACKGROUND_JOBS` | 設為 `1` 啟用 FastAPI 背景工作。氣象署雙資料集每 60 秒同步，Email 佇列約每 10 秒處理。 |
| `SHELTER_CWA_API_KEY` | 氣象署授權碼。 |
| `SHELTER_CWA_API_KEY_FILE` | 讀取純文字授權碼的路徑。直接設定優先，讀取時去除前後空白。 |
| `SHELTER_SMTP_ENV_FILE` | 設定檔路徑。以 `KEY=VALUE` 填入 `SMTP_HOST`、`SMTP_PORT`、`SMTP_USER`、`SMTP_PASS`、`MAIL_FROM`、`MAIL_FROM_NAME`。支援空行、註解及引號。 |
| `SHELTER_SMTP_HOST`、`SHELTER_SMTP_PORT`、`SHELTER_SMTP_USER`、`SHELTER_SMTP_PASS` | 個別覆寫 SMTP 主機、連接埠、帳號及密碼。 |
| `SHELTER_SMTP_MAIL_FROM`、`SHELTER_SMTP_MAIL_FROM_NAME` | 個別覆寫寄件地址及寄件者顯示名稱。 |

以服務帳號、服務使用的 `SHELTER_DATA_DIR` 與相同憑證設定執行管理指令。下列指令相對於專案目錄。SMTP 連線使用 STARTTLS。SMTP 缺少必要設定時，信件通道停用，App 內通知仍可查閱。

| 指令 | 用途 |
|---|---|
| `python -m app.cli v1-cwa-sync --once` 或 `--loop` | 執行一次氣象署同步或持續同步。首次完整同步只匯入歷史資料。 |
| `python -m app.cli v1-notify-worker --once` 或 `--loop` | 處理一批到期郵件工作或持續處理。暫時錯誤會退避重試。 |
| `python -m app.cli v1-inject-earthquake <path.json>` | 在隔離的開發資料庫注入一筆氣象署格式的測試資料。先用替身完成雙資料集同步，才能走到地震明細。 |
| `python -m app.cli v1-send-test-email <to>` | 透過已設定的 SMTP 送出一封純文字測試信，終端只印成功或失敗。 |

`prune` 也清除超過 30 天的收件匣通知及相應郵件佇列。紀錄只寫固定錯誤代碼。地震報告同步成功時供 App 查詢。真實事件仍須管理員手動開啟。

## 先在本機做測試

在伺服器另建測試虛擬環境（測試不用寫正式資料目錄）：

```bash
cd /opt/taipei-shelter
python3 -m venv /tmp/anxing-test-venv
/tmp/anxing-test-venv/bin/python -m pip install -r requirements-dev.txt
/tmp/anxing-test-venv/bin/python -m pytest -q
/tmp/anxing-test-venv/bin/python scripts/http_smoke.py --url http://127.0.0.1:8765
```

不要以 `pytest` 通過取代實際 `curl`、瀏覽器與 systemd 的健康狀態驗證。

## 從 Mac 經 SSH 開啟 Debian 網頁

不必對外暴露 8765：

```bash
ssh -L 8766:127.0.0.1:8765 YOUR_DEBIAN_SSH_ALIAS
```

Mac Chrome 開 `http://127.0.0.1:8766/`。因為 Host 是 `127.0.0.1:8766`，預設 Host 名單允許；同源 API 與離線 Service Worker 可以運作。

## 有網域時的反向代理

修改 `deploy/nginx.conf.example` 的網域，並在 `/etc/taipei-shelter.env` 設定：

```ini
SHELTER_ALLOWED_HOSTS=localhost,127.0.0.1,drill.example.com
```

檔案權限設為 `root:root 600`。Nginx 範例只是 HTTP 轉發起點，對外使用請另配置可信 HTTPS 憑證；Service Worker、登入憑證與個人資料不應透過公開 HTTP 傳輸。啟用後執行 `sudo nginx -t`、重新載入 Nginx 並重啟服務。

僅一個可信反向代理直接連接本機 Uvicorn；若改變代理層數，需重新設定可信 forwarded IP 範圍。沒有啟用公開跨來源 CORS。不要把管理金鑰放在 query string。

## 備份與清理

```bash
sudo install -d -o anxing -g anxing -m 700 /var/backups/taipei-shelter
sudo -u anxing env SHELTER_DATA_DIR=/var/lib/taipei-shelter \
  /opt/taipei-shelter/.venv/bin/python -m app.cli backup \
  /var/backups/taipei-shelter/backup-2026-10-21.sqlite3
sudo -u anxing env SHELTER_DATA_DIR=/var/lib/taipei-shelter \
  /opt/taipei-shelter/.venv/bin/python -m app.cli prune
```

不要在服務執行時只複製 `.sqlite3`、漏掉 WAL；使用 `backup` 產生一致快照。還原時先停止服務，備份現有資料，替換資料庫並確保 `anxing` 擁有、權限600；舊的 WAL／SHM 必須與舊資料庫一起移出，不能與新備份混用。重新啟動後檢查健康、資料版本及登入。

可選擇安裝每日清理 timer（這些檔案僅隨附，未自動安裝）：

```bash
sudo cp deploy/taipei-shelter-prune.service deploy/taipei-shelter-prune.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now taipei-shelter-prune.timer
```

## 故障檢查

```bash
sudo journalctl -u taipei-shelter -n 80 --no-pager
curl -i http://127.0.0.1:8765/api/health
curl -i http://127.0.0.1:8765/api/v1/health  # 503 時 details.unavailable 列出缺的項目
sudo systemctl restart taipei-shelter
```

- 400 Host 錯誤：將實際網域加入 `SHELTER_ALLOWED_HOSTS` 後重啟。
- 403 管理錯誤：確認使用同一資料目錄產生的金鑰。
- 413：JSON 上限32KB、照片上限2MB；代理與後端都會限制。
- 409 無路線：核對開設、容量、保留無障礙名額、入口未知、必要需求與封路；不要直接放寬限制。
- 登出後仍有負載：已到達人數已轉為匿名背景統計，需管理端校正，不能當作空位。

## 選用容器

`Dockerfile` 使用 Debian bookworm 基底，資料掛載於 `/data`。此交付環境沒有 Docker，未進行容器建置驗證。

```bash
docker build -t anxing-drill .
docker volume create anxing-data
docker run --rm --name anxing -p 127.0.0.1:8765:8765 \
  -v anxing-data:/data anxing-drill
```
