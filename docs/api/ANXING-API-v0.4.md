# 安行 ANXING｜App 與後端 API 串接文件

**v0.4 · 開發契約 · 2026-12-01**

涵蓋中央氣象署地震報告、臺北市手機端避難演練與真實地震後的分流、離線資料包與避難卡，供 App、後端與測試人員開發和驗收。現有 GitHub 版本提供 OSM 算路與合成路網演練原型。本文為新版介面契約，範例中的地震、ID、路段及場所狀態均為演練資料。

[OpenAPI 3.1 規格](anxing-openapi-v0.4.yaml)可匯入 Swagger Editor 或支援 OpenAPI 3.1 的工具，讓 App 使用範例回應先做畫面與流程。App 與後端以 v0.4 一起聯調，`/api/v1` 為 HTTP 路徑版本。

## v0.4 變更摘要（2026-12-01）

- 裝置通知註冊改為登入帳號的 App 內收件匣與 Email 設定。地震報告與改道 Email 可個別開啟，預設皆關閉。
- Google 權限為 `openid email`，僅保存 Google 已驗證的 Email。本人可從 `GET /me` 取得完整地址。
- 改道增加 `shelter_paused`，表示管理員暫停推薦。管理員開始事件時可指定行政區或場所。

## v0.3.1 變更摘要（2026-12-01）

| 問題 | v0.3.1 的改動 |
|---|---|
| 管理員審核路況時只拿到 `edge_id`，無法在地圖上看到位置。 | 新增 `GET /road-segments/{edge_id}`，既有 schema 與欄位不變。 |

## v0.3 變更摘要（2026-11-30）

依 `docs/ROADMAP.md`「已決定」（2026-11-30）修改：

| 決定 | v0.3 的改動 |
|---|---|
| 第一次使用要登入，之後離線可開 | 新增 `GET /offline-bundle`：有版本號的名冊目的地、官方指引與緊急電話，App 存在手機上；版本相同回 304。新增 `POST /evacuation-cards`：算一個地點最近的室外空曠處與收容處所。 |
| 真實地震也啟用分流 | 事件 `mode` 增加 `real`；新增 `POST /admin/events`、`POST /admin/events/{event_id}/end`，由管理員在氣象署報告同步後手動開始，同步本身不會自動開始事件。事件回應增加 `earthquake_id`、`notice`；真實事件的 `ends_at` 在結束前為 `null`。 |
| 真實事件只導向室外，室內要確認開設 | 場所增加 `kind`（`refuge` 室外空曠處／`shelter` 室內收容處所）與 `opening`（開設依據）。新增 `PUT /admin/shelters/{shelter_id}/opening`，記錄公告來源、網址與發布時間。`real` 事件中沒有開設依據的室內處所 `navigation_enabled=false`、原因 `opening_unconfirmed`。 |
| 公告不得寫成官方警報 | 公告可用於 `real` 事件；標題或內容含「警報、警訊、疏散令、官方、地震速報、政府命令、市府命令、消防局命令、請立即撤離」中任一用語時回 `422 ANNOUNCEMENT_LOOKS_OFFICIAL`。 |
| 上架前加 Apple 登入 | v0.3 不含；對外 TestFlight 或上架前再加 `POST /auth/apple`。 |

**與 ROADMAP 的一處差異（2026-11-30 已確認採用）**：ROADMAP 寫離線資料包含「本人避難卡」。v0.3 改成伺服器**不保存**避難卡的位置：`POST /evacuation-cards` 只計算、不寫入，卡片由 App 存在手機上，離線資料包只有不含個人資料的公共資料。理由是住家位置屬於敏感個資，伺服器不需要保存它也能做到離線。若要跨裝置同步避難卡，再另外設計同意與刪除流程。

**勘誤（2026-11-30）**：v0.3 原本只在 `POST /auth/google` 列出 `403 ACCOUNT_DISABLED`，但後端會先檢查每個需登入請求的帳號狀態，帳號停用時一律回這個錯誤。OpenAPI 現在在所有需登入的操作（含 `POST /auth/logout`、`GET /me` 與管理端）都列出 `403`，並新增 `HTTP403AccountDisabled` 回應；管理端的 `403` 仍可能是 `FORBIDDEN`，以 `code` 區分。欄位與範例沒有變動。

## 串接順序

| 時機 | App 呼叫 | 畫面與操作 |
|---|---|---|
| 首次登入 | `POST /auth/google` → `GET /offline-bundle` → `GET /events/active` | 取得安行登入憑證，下載離線資料包存在手機上。顯示目前事件或等待事件開始。登入後即可查看 App 內通知。Email 類型可在設定中個別開啟。 |
| 之後開啟 App | `GET /offline-bundle`（帶 `If-None-Match`） | 有網路時檢查資料包版本，304 沿用手機上的資料；沒有網路或登入過期時直接用手機上的資料包與避難卡。 |
| 製作避難卡 | `POST /evacuation-cards` | 使用者選住家、公司或學校的位置；App 把回應連同使用者自填的標題、家人集合點存在手機上，可列印或存成圖片。 |
| 讀取地震報告 | `GET /earthquakes` → `GET /earthquakes/{earthquake_id}` | 顯示官方地震報告日期、震央、規模、深度、各地震度和來源。 |
| 開始導航 | `GET /shelters`（選用）→ `POST /routes` | 顯示臺北市場所和路線。省略目的地時由後端選擇最近的可導航場所。 |
| 導航途中 | 收到改道通知、回到前景或前景輪詢時 `GET /routes/{route_id}` | 收到 `reroute_required` 即將舊線標示為需更新；使用目前位置重算。 |
| 已到達 | `POST /check-ins` → `GET /check-ins/{check_in_id}` → `PUT /check-ins/{check_in_id}/crowd-rating` | GPS 判斷或手動報到。收件匣和報到頁都可開啟同一評分頁。 |
| 離開或查人數 | `GET /me/presence`、`PUT /check-ins/{check_in_id}/departure`、`GET /shelters/{shelter_id}/occupancy` | 恢復本人在場畫面，記錄離場並查詢在場 App 帳號數與評分。 |
| 發現路況 | `GET /road-segments/nearby` → `POST /road-reports` | 點選路段，選「封閉」或「擁擠」。送出後顯示待審核。 |
| 管理端確認災情 | `GET /admin/road-reports` → `GET /road-segments/{edge_id}` → `PATCH /admin/road-reports/{report_id}` | 確認、駁回或解除。確認後由後端更新路況與受影響的路線，並排入通知。 |

## 共通約定

| 項目 | 串接規格 |
|---|---|
| Base URL | `https://{backend-host}/api/v1`。開發環境主機名稱由部署人員提供。本文路徑均相對於 Base URL。 |
| JSON | 請求使用 `Content-Type: application/json`，含資料的成功回應直接回傳物件。HTTP 204 沒有 body。個人資料回應使用 `Cache-Control: no-store`。 |
| 登入 | 除健康檢查、Google 登入與 token 刷新外，請帶 `Authorization: Bearer <access_token>`。管理端另外檢查伺服器配置的角色。帳號停用時，所有需登入的端點都回 `403 ACCOUNT_DISABLED`。 |
| 時間 | 使用 UTC RFC 3339，尾碼 `Z`，例如 `2027-01-11T02:04:00Z` 對應臺北時間 10:04。有效期限由後端時間判斷。 |
| 座標 | 表單與查詢用 WGS84 `lat` 和 `lon`。GeoJSON 路線中的每點依 `[lon, lat]` 排列。後端用臺北市行政邊界驗證定位與路況查詢點。 |
| ID | 使用者、裝置、事件、地震、路線、報到、回報、公告均為 UUID。名冊 ID 和 OSM 路段 ID 是區分大小寫的字串。App 原樣保存與送回。 |
| 分頁 | 首次省略 `cursor`。收到 `next_cursor` 後，以相同篩選條件查下一頁；`null` 表示結束。 |
| 重送 | `POST /routes`、`POST /check-ins`、`POST /road-reports` 與發布公告須帶 `Idempotency-Key: <UUID>`。同一次操作重送沿用原 key 與原 body。 |

後端以使用者、路徑、方法及 key 辨識操作。成功結果保留 **24 小時**，同 key、同請求回傳原始成功狀態碼與 body；若需要最新狀態，再呼叫該資源的 GET。同一 key 搭配不同內容回 `409 IDEMPOTENCY_KEY_REUSED`。原請求仍在處理時回 `409 REQUEST_IN_PROGRESS`，App 稍後沿用原 key 重試。資料寫入、成功結果登記與通知排程在同一交易完成。

## 第一人｜帳號、地震同步與通知

- App 啟動先顯示 Google 登入，完成後才開啟功能頁。新版使用 `POST /auth/google` 建立登入，現有訪客 API 和表單從新版 App 的可用介面移除。下方端點使用安行工作階段。
- App 產生並保存安裝專用的 `device_id`。App 以系統瀏覽器執行 Google OAuth（授權碼＋PKCE，要求 `openid email`）或該平台官方 SDK 取得 Google ID token，iOS 版採前者；後端驗證 Google ID token 的簽章、簽發者、受眾及效期，以 `sub` 對應安行 `user_id`。角色由後端配置。App 持有後端簽發的 access token 與 refresh token，並以系統安全儲存保存。[Google ID token 驗證](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token)
- 初版 access token 有效 **15 分鐘**，refresh token 有效至首次登入後 **30 天**。刷新時輪換 refresh token，維持原工作階段的到期時間。App 合併同時發生的刷新要求，刷新成功後重試原 API 一次，原操作的 idempotency key 保持相同。若已失去有效 refresh token，重新走 Google 登入。
- 登出撤銷目前工作階段的兩種 token。換帳號成功時，後端撤銷該裝置上舊帳號的工作階段。App 清除前一帳號的本機狀態。
- 登入時僅保存 ID token 中 `email_verified=true` 的 Google Email，並以本次驗證結果更新或清除地址。Email 只用於本人開啟的通知。管理員帳號列表不含地址，停用帳號時移除地址，日誌不記錄地址或 token。
- 第一個管理員由部署端依已核實的 Google `sub` 初始化。既有管理員用 `GET /admin/users` 查詢帳號，用 `PATCH /admin/users/{user_id}/access` 設定角色 `member`／`admin` 與狀態 `active`／`disabled`。異動帶 `expected_version` 和理由。後端保留操作紀錄並撤銷受影響帳號的工作階段。最後一位有效管理員須保留，角色與狀態在交易內檢查。

### 氣象署地震資料

- Linux 背景工作定期讀取中央氣象署資料擷取 API 的顯著有感報告 `E-A0015-001` 和小區域有感報告 `E-A0016-001`。聯調預設每 60 秒查一次，每個來源只允許一個正在執行的同步工作。授權碼放在後端環境設定。接收 2026 年 6 月異動後的格式，實作時用官方範例與有授權的回應確認實際 JSON 層級。[API 目錄](https://opendata.cwa.gov.tw/dist/opendata-swagger.html) · [欄位異動公告](https://opendata.cwa.gov.tw/announcement/news/316?page=1)
- 對應公開欄位：`OriginTime` 轉換為 `occurred_at`（UTC）；`EpicenterLatitude`、`EpicenterLongitude` 和 `Location` 對應 `epicenter` 與 `location_text`；`MagnitudeValue`、`MagnitudeType` 和 `FocalDepth` 對應 `magnitude`、`magnitude_type`、`depth_km`。各地震度從地區敘述、縣市與 `AreaIntensity` 轉為 `intensities`，由震度高至低排序，同震度依地區名稱排序。「最大震度」彙總列省略，缺值用 `null` 並排在最後。[官方資料集](https://opendata.cwa.gov.tw/dataset/earthquake)
- 首選具有識別力的官方報告編號建立來源對應，遇到共用序號（如小區域年度尾碼 000）用官方明細網址。兩者缺少時，以來源、原始發震時間與震央座標做精確比對。跨來源只有在同一官方明細網址，或發震時間與震央均一致且能唯一對應時才合併。以正規化內容摘要辨認重複資料；較新的官方 `IssueTime` 且內容有變才更新既有 `earthquake_id` 與增加 `version`。缺少官方發布時間的內容異動記錄供查核。
- API 讀本機同步資料，首次完整同步前回 `503 SERVICE_UNAVAILABLE`。兩個來源都成功時更新 `last_complete_sync_at`；上游失敗暫時保留上一版，成功時間超過 5 分鐘時標示 `sync_status: stale`。加入重試退避及失敗紀錄，單筆欄位解析失敗記錄錯誤並保留該筆舊資料。
- 以官方報告的臺北市震度大於 0 作為地震通知條件。首次匯入的歷史報告供查詢。後續新報告在發震 30 分鐘內且符合條件時，向所有有效帳號寫入 `earthquake_report`，並依設定排入 Email。同一 `earthquake_id` 只通知一次，報告修訂可在明細讀取。App 內地震通知標題使用「氣象署地震報告」。氣象署資料同步不會開始事件或改變避難場所狀態。正式同步使用氣象署授權碼，開發時可注入樣本。

## 第二人｜事件、避難所與基礎導航

- `GET /events/active` 回傳唯一的進行中事件。演練事件及開設場所由後端在演練前配置（或用 `POST /admin/events` 建立）；事件處於 `starts_at ≤ now < ends_at` 時接受導航、報到與回報。演練期間固定名冊與路網版本。資料供應方更新 OSM 後，下一場事件才使用新路網。
- **真實事件（`mode: real`）**：只能由管理員在氣象署地震報告同步後，用 `POST /admin/events` 指定 `earthquake_id` 手動開始；氣象署同步本身不會開始事件。同一時間只有一個進行中事件，已有事件時回 `409 EVENT_ALREADY_ACTIVE`。開始時路網與名冊固定為當下版本，`ends_at` 為 `null`，直到管理員 `POST /admin/events/{event_id}/end`。App 在事件畫面最上方顯示 `notice`，並一律先顯示官方指引與 119。
- **真實事件的目的地**：預設只有 `kind: refuge`（室外空曠處）可導航。`kind: shelter`（室內收容處所）要管理員依區公所或官方公告用 `PUT /admin/shelters/{shelter_id}/opening` 設定 `open` 後才推薦，依據（來源、網址、發布時間）記在 `opening`；沒有依據時 `navigation_enabled=false`、`navigation_disabled_reason: opening_unconfirmed`。擁擠評分、路況回報、改道規則和演練相同。
- 場所的 `operational_status` 表示開設狀態，`crowd_status` 表示近期擁擠回報。演練設定開設、座標可用、擁擠未暫停且適用於本次活動的場所才可導航。App 以 `navigation_enabled` 控制選取，依 `navigation_disabled_reason` 顯示原因。名冊來源的未知狀態顯示「開設待確認」。`entrance` 含入口座標、樓梯、查核等級、來源與日期，無資料時為 `null`。現場已查核的入口優先作為導航與 GPS 到離場的參考中心，演練可退回名冊座標並標示來源。
- 路線採統一步行模式。後端先排除確認封閉的路段，對各可導航場所計算加權通行時間最短的可達路線，然後選擇其中實際步行距離最短的場所。距離相同時依場所 ID 排序。指定目的地時只計算該場所，無法抵達就回應原因。App 顯示 `has_stairs`、已知入口條件、後端 `warnings` 和地圖資料來源 `attribution`。
- `steps` 依行進順序排列，`start` 為當步開始座標，`maneuver` 供 App 顯示方向；步驟含有任一路段為樓梯時，`has_stairs` 為真。GeoJSON 路線末端供 App 顯示抵達位置。使用具有效力的路網與狀態快照計算後，後端應在建立路線前再次比對版本；狀態持續變動時回 `409 ROUTING_STATE_CHANGED`。
- `distance_m` 是走路距離，`duration_seconds` 是從此次起點到目的地的估計步行時間，含目前路況權重。預計抵達時間以 `created_at + duration_seconds` 顯示；重算時更新。起點超出臺北市回 `422 OUTSIDE_TAIPEI`，道路不連通或所有目的地排除時回 `409 NO_ROUTE`。
- `routing_revision` 隨事件中有效道路或場所導航狀態的變化單調增加。GET 路線時後端依當前版本重查這條路線是否受影響。App 接到改道通知或回前景立即查一次。前景導航期間按事件的 `route_poll_seconds` 查詢，預設 15 秒。斷線可顯示最後取得的路線與離線提示，重新連線後先重查狀態。

| 路線狀態 | 前端行為 |
|---|---|
| `active` | 顯示路線，可報到或主動重算。 |
| `reroute_required` | 停止以原線引導，顯示封閉、擁擠或場所暫停原因。前景且定位可用時，以目前座標與 `previous_route_id` 立即重算。道路異動先重算原目的地，若無路或場所暫停，再省略 `destination_shelter_id` 搜尋其他場所。換站時顯示新場所。 |
| `superseded` | 舊線已被成功建立的新線取代；以新線指引。 |
| `completed` | 已報到；依 `check_in_id` 開啟評分流程。 |
| `expired` | 路線逾時或事件結束。重查目前事件後再建立路線。 |

開始導航後預設 **60 分鐘**有效，最晚到事件結束。重算成功才將舊線轉為 `superseded`；重算失敗時舊線維持原狀態。每條舊線只可成功建立一條替代路線，並行重算的另一請求回 `409 ROUTE_NOT_ACTIVE`。若舊線因路況需改道，後續路況改善仍保留改道提示，直到重算、到期或結束。完成與被取代的路線保留終態。

重算請求範例

```json
{
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "origin": {"lat": 25.0423, "lon": 121.5352},
  "previous_route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546"
}
```

## 第三人｜抵達、離開、人數與動態分流

- App 在使用者允許定位且導航進行中取得兩筆 GPS 樣本，符合進入條件即用 `method: gps` 報到。報到後取得符合離開條件的兩筆樣本時可送 GPS 離場。定位權限不足或準確度較差時，畫面保留「我已抵達」「我已離開」，用 `method: manual` 送出。App 重啟時用 `GET /me/presence` 恢復畫面；只在使用者授權的定位情境採樣。
- 預設兩筆 `fixes` 需依時間遞增，間隔至少 **5 秒**，觀測於請求前 **60 秒**內，容許快於伺服器 **10 秒**，每筆的 `accuracy_m` 至多 **30 公尺**。到達時每筆「距參考中心的距離＋準確度半徑」至多 **75 公尺**；離開時每筆「距離－準確度半徑」至少 **120 公尺**。後端重算距離並檢查事件門檻。若無已查核入口，採演練場所的名冊座標。
- 初次報到需有本人有效路線。成功時，後端在同一交易建立 `present` 紀錄、完成路線及寫入評分通知。同一事件中，一個帳號最多有一筆在場紀錄。同一路線重送或另一路線到達同一仍在場的場所，回 `200` 和已存在紀錄；新路線可一併標記完成並關聯到該筆紀錄。已在其他場所時回 `409 ACTIVE_PRESENCE_EXISTS`，App 提示先離場。每條路線只能關聯一筆報到。
- 離場後以 `PUT /check-ins/{check_in_id}/departure` 寫入 `departed`、離場時間與方式。在場人數以 `present` 且尚未離場的唯一帳號數計算。離場重送回既有結果，離場後可用一條新的導航路線再次報到。事件結束時將未離場的紀錄以 `event_ended` 收尾。App 顯示「App 已報到在場人數」，離場尚未送達時保留同步狀態。
- 評分截止為報到後 **30 分鐘**與事件結束兩者較早者，回傳於 `rating_deadline`。首次評分只接受 1–5 級整數。已評過的相同分數重送仍回 200，嘗試修改分數回 `409 RATING_ALREADY_SUBMITTED`。
- 初始門檻為 **15 分鐘內至少 3 個已報到的不同帳號評 5 級**。採伺服器收件時間與滑動視窗，同一帳號再次報到後評分時，該場所仍只取視窗內最新一票。離場會更新在場人數；已收的評分有效至視窗結束。達門檻即設為 `paused` 並暫停推薦；有評分且未達門檻為 `reported`，沒有評分為 `unknown`。入口正常開設的場所，在門檻消退或覆寫到期後恢復推薦。
- 場所暫停時更新 `routing_revision`、向受影響的在途路線發送 `route_changed`（擁擠為 `shelter_crowded`，管理員暫停為 `shelter_paused`）。App 重算時省略目的地，由後端剔除暫停場所並推薦其他合格場所。統計 API 回傳各級彙總及 `as_of`。
- 管理員可設定有期限的 `force_pause` 或 `force_allow`，到期恢復 `auto`。期限須晚於現在且不晚於事件結束。`force_allow` 只解除擁擠限制，場所開設與座標條件仍適用。

GPS 報到請求範例

```json
{
  "route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546",
  "method": "gps",
  "fixes": [
    {"location": {"lat": 25.04258, "lon": 121.53481}, "accuracy_m": 12, "observed_at": "2027-01-11T02:05:48Z"},
    {"location": {"lat": 25.04260, "lon": 121.53485}, "accuracy_m": 10, "observed_at": "2027-01-11T02:05:55Z"}
  ]
}
```

## 第四人｜道路災情與即時改道

App 可把 GPS 樣本的 `lat`、`lon` 帶入附近路段查詢，讓使用者從候選的 OSM 路段選定回報對象。回傳含路段投影點 `matched_location`、距離與幾何。App 也可從地圖點選或使用本人路線的 `steps[].edge_ids`。送出時後端以 `graph_version` 和 `edge_id` 驗證路段，若有 `gps_fix` 則檢查觀測時間、準確度、臺北市範圍，並檢查定位點距所選路段不超過 **60 公尺**。路網版本不符時，App 重新取事件並清除舊選擇。

App 與管理端可用 `GET /road-segments/{edge_id}` 依 ID 取得路段名稱與幾何，用來在地圖上標示回報位置。

可回報封閉 `closure` 或擁擠 `congestion`。擁擠需帶 `congestion_level`（1–5），封閉省略該欄位。回報觀測時間可比伺服器快最多 60 秒，最早為送出前 24 小時。相同帳號對同一事件、路段與類型在 5 分鐘內重送未駁回、未解除、未逾期的回報時，回傳既有紀錄。

| 回報狀態 | 有效條件與效果 |
|---|---|
| `pending` | 等待人工核實，可轉為 `confirmed` 或 `rejected`。維持現有路線狀態。 |
| `confirmed` | 封閉使路段排除，直到管理員解除或事件結束。擁擠加入有效統計，達門檻後套用動態權重。 |
| `rejected`／`resolved`／`expired` | 回報沒有有效路況。已確認的回報可轉為 `resolved`；擁擠到期由系統轉為 `expired`。 |

- 擁擠效期從確認時開始，預設 **30 分鐘**，最多到事件結束。對同一事件與路段，各帳號只取最新且仍有效的已確認擁擠回報。初始門檻是 **2 個不同帳號各回報 4 級以上**，取達門檻帳號的最高級。4 級時將基礎通行時間乘 **2.0**，5 級乘 **2.5**。未達門檻權重為 1；有有效封閉則排除該段，權重為 `null`。App 從 `GET /road-segments/{edge_id}/traffic` 查詢各級統計與有效權重。
- 多筆封閉只形成一次封閉效果，所有有效封閉回報都解除後才恢復。確認、解除或系統逾期會更新回報 `version`。管理端遇 `409 VERSION_CONFLICT` 時重新載入。有效路況變動時重算路段權重與事件版本。
- 路段新封閉或通行成本升高，後端找出經過該路段的在途路線，標成 `reroute_required` 並送出「道路封閉」或「路況更新」的改道通知。App 依導航狀態中的改道流程更新。找不到任何替代路線時顯示 `NO_ROUTE`，並維持舊路線需要更新的狀態。

## App 內通知與 Email

後端在業務交易中寫入收件匣及適用的 Email 佇列。`NotificationData` 內的值均為字串，包含 `type`、`notification_id`，事件通知另含 `event_id`。同一 `notification_id` 只顯示一次，開啟時以對應 API 的最新狀態為準。

| `type` | 附加欄位 | App 內收件匣 | Email |
|---|---|---|---|
| `crowd_rating_requested` | `check_in_id` | 報到帳號，開啟評分頁 | 無 |
| `route_changed` | `route_id`、`reason`、`routing_revision` | 受影響的在途路線帳號，開啟路線 | 已驗證 Email 且開啟改道 Email，最晚至事件結束 |
| `event_announcement` | `announcement_id` | 事件中有在途路線或仍在場的帳號，開啟該公告 | 無 |
| `earthquake_report` | `earthquake_id` | 符合臺北市地震通知條件時送所有有效帳號，開啟地震明細 | 已驗證 Email 且開啟地震報告 Email，最晚至發震後 30 分鐘 |

```json
{
  "type": "route_changed",
  "notification_id": "fa709e52-8b42-4565-a94a-664bcd3bd244",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546",
  "reason": "road_closed",
  "routing_revision": "13"
}
```

演練及真實事件共用通知類型。依《氣象法》，Email 主旨與內容避免地震警報或官方指示用語。

- `earthquake_report` 的 Email 主旨為「安行：臺北市有感地震通知」。內文以「以下資料來源為中央氣象署地震報告，由安行 App 轉知，非官方發布。」開頭，接著列出寄送當下報告的發震時間（臺北時間）、規模、臺北市震度、震央敘述及有提供的氣象署明細連結。
- `route_changed` 的 Email 主旨為「安行：避難參考路線已更新」。內文說明改道原因，來自使用者回報時附「依使用者回報，未經官方查證」。

Email 頁尾說明如何在 App 設定中關閉該類 Email。Email 佇列在資料庫內以 `notification_id` 為主鍵，Email 的 `Message-ID` 由 SMTP 伺服器提供。暫時發送失敗在期限內重試，`prune` 清除超過 30 天的通知和 Email 佇列紀錄。

## 錯誤與重試

```json
{
  "code": "DESTINATION_UNAVAILABLE",
  "message": "此場所目前暫停導航，請選擇其他場所。",
  "request_id": "fa709e52-8b42-4565-a94a-664bcd3bd244",
  "details": {"reason": "crowd_paused"}
}
```

App 用 `code` 判斷流程，用 `message` 顯示繁中提示，回報問題時附 `request_id`。後端日誌用相同 ID 查詢。僅在有可供 App 使用的補充資訊時回傳 `details`。

| HTTP | `code` | 前端處理 |
|---|---|---|
| 400 | `BAD_REQUEST` | JSON 或分頁游標格式錯誤。修正後重送。 |
| 401 | `AUTH_REQUIRED`、`GOOGLE_TOKEN_INVALID`、`SESSION_EXPIRED`、`REFRESH_INVALID` | App token 失效先刷新；Google 或 refresh 驗證失敗時引導重新登入。 |
| 403 | `FORBIDDEN`、`ACCOUNT_DISABLED` | `FORBIDDEN` 顯示權限不足或裝置 ID 與登入裝置不符。`ACCOUNT_DISABLED` 可能出現在任何需登入的端點：顯示帳號停用，清除本機登入憑證並回到登入畫面。 |
| 404 | `NOT_FOUND`、`NO_ACTIVE_EVENT` | ID 不存在或不屬於本人時顯示查無資料；沒有演練時停留在事件入口。 |
| 409 | `EVENT_NOT_ACTIVE`、`GRAPH_VERSION_MISMATCH`、`ROUTING_STATE_CHANGED` | 重取事件或導航資料，再由使用者發起操作。 |
| 409 | `DESTINATION_UNAVAILABLE`、`NO_ROUTE`、`ROUTE_NOT_ACTIVE` | 顯示場所或路線狀態。依畫面改選目的地、調整位置或重新導航。 |
| 409 | `ACTIVE_PRESENCE_EXISTS` | 查詢目前在場紀錄並提供離場入口。 |
| 409 | `RATING_WINDOW_CLOSED`、`RATING_ALREADY_SUBMITTED` | 關閉評分表或顯示已送出的評分。 |
| 409 | `VERSION_CONFLICT`、`INVALID_TRANSITION` | 管理端重新讀取審核狀態。 |
| 409 | `LAST_ACTIVE_ADMIN` | 保留目前管理員。新增另一名有效管理員後才能調整此帳號。 |
| 409 | `EVENT_ALREADY_ACTIVE` | 管理端先結束目前事件，再開始新事件。 |
| 409 | `IDEMPOTENCY_KEY_REUSED`、`REQUEST_IN_PROGRESS` | key 對應不同內容時為新操作產生新 key；原操作仍在處理時稍後沿用原 key。 |
| 422 | `VALIDATION_ERROR`、`OUTSIDE_TAIPEI` | 標示欄位錯誤，或請使用者在臺北市範圍內選點。 |
| 422 | `OPENING_NOT_APPLICABLE`、`ANNOUNCEMENT_LOOKS_OFFICIAL` | 開設狀態只能設定在室內收容處所；公告改寫成不像官方警報的文字。 |
| 422 | `GPS_FIX_INVALID`、`GPS_OUTSIDE_ARRIVAL_ZONE`、`GPS_INSIDE_DEPARTURE_ZONE`、`GPS_EDGE_MISMATCH` | 重新定位。到離場可用手動入口，回報道路可重新選擇路段。 |
| 429／503 | `RATE_LIMITED`、`SERVICE_UNAVAILABLE` | 遵守 `Retry-After`；缺少時短暫退避後重試，寫入沿用原 key。 |

## 分工、驗收與部署

| 主責 | 聯調應確認的情境 |
|---|---|
| 第一人 | Google 登入、拒絕舊訪客憑證、登出與過期刷新。管理員調整角色、停用帳號、最後管理員保護。以相同地震樣本重跑同步、模擬上游暫停，並驗證地震明細、收件匣去重及 Email 選擇加入。 |
| 第二人 | 驗證臺北市界內外、不可達目的地、場所入口與樓梯、最近合格場所、步行距離、ETA 和轉向。確認 App 能畫 GeoJSON 路線。 |
| 第三人 | GPS 進入和離開、位置漂移不誤判、手動備援、同帳號併發報到。三個帳號各自報到並評 5 級，第四個在途帳號收到換站提醒。離場、人數回減、門檻到期後恢復推薦。 |
| 第四人 | GPS 匹配與路段誤配提示、道路 1–5 級聚合、管理員審核。測試 4 級和 5 級加權、封閉優先及所有有效封閉解除。實機驗證收到道路封閉後改道、重新搜尋仍無路時顯示 `NO_ROUTE`。 |
| 離線與避難卡（B6、I7） | 第一次登入後下載資料包；飛航模式重開 App 仍可看名冊與避難卡；登入過期仍可開啟；資料包版本相同回 304；換帳號清除前一帳號的避難卡。伺服器與日誌都沒有避難卡的位置。 |
| 真實事件（B7、L2） | 沒有氣象署報告時不能開始 `real` 事件；開始後只有室外空曠處可導航，室內處所顯示 `opening_unconfirmed`；管理員依公告設定開設後才推薦，依據可查；畫面與改道 Email 標示「依使用者回報，未經官方查證」；結束事件後路線轉為 `expired`。 |
| Linux 部署 | 從目標 Linux 主機啟動既有 FastAPI 和 SQLite 部署配置；HTTPS、快照與資料庫磁碟掛載、備份恢復、背景同步與 Email 一起驗證。健康檢查使用 GET `/api/v1/health`。 |

測試環境需提供 HTTPS Base URL、Google 登入用的 Client ID、至少一位管理帳號、測試用 SMTP 設定、CWA 授權碼和可重置的演練事件。部署端以環境設定或憑證服務保存私密資料。請求與通知日誌省略 Email、token 和精確個人座標。到離場定位用於本次判斷，紀錄僅保存方式、時間和狀態。道路回報保存選定路段與觀測時間。重用 OSM 步行圖、名冊快照及部署範例，照既有結構加入 `/api/v1`。App 以本契約的欄位進行整合。[既有算路](https://github.com/cloud-driver/taipei-shelter/blob/b6a201ca559b54a3fb9b73e71f377dd3e55808f7/app/public_map.py) · [既有回報](https://github.com/cloud-driver/taipei-shelter/blob/b6a201ca559b54a3fb9b73e71f377dd3e55808f7/app/main.py) · [Debian 部署](https://github.com/cloud-driver/taipei-shelter/blob/b6a201ca559b54a3fb9b73e71f377dd3e55808f7/docs/DEBIAN.md)

GPS 半徑、擁擠門檻、評分期限、輪詢週期、道路權重和氣象署同步頻率為 **v0.4 聯調預設**（與 v0.2 相同）。App 從事件回應讀取演練門檻，氣象署同步參數由後端配置。下方成功回應為各端點的獨立測試範例。

## API 逐支參考

### 帳號

#### `POST /auth/google` · 用 Google 登入

用 Google OAuth（系統瀏覽器＋PKCE）或官方登入 SDK 取得 Google ID token。後端驗證後建立或取得使用者，簽發綁定此安裝 ID 的 App 工作階段。

權限 **公開**

請求 JSON

```json
{
  "id_token": "example_google_id_token",
  "device_id": "0f508894-c2ed-4a5f-aeff-50f83b5d0c56"
}
```

**200** 登入完成

```json
{
  "token_type": "Bearer",
  "access_token": "example_access_token",
  "access_expires_at": "2027-01-11T02:19:00Z",
  "refresh_token": "example_refresh_token",
  "refresh_expires_at": "2027-02-10T02:04:00Z",
  "user": {
    "user_id": "9dd1a61b-5379-4dca-923f-4b4be53d2178",
    "role": "member",
    "email": null
  }
}
```

**401** `GOOGLE_TOKEN_INVALID`

**403** `ACCOUNT_DISABLED`

#### `POST /auth/refresh` · 更新 App 工作階段

用目前的 refresh token 取得並輪替兩種 token。App 同一時間只送一個刷新請求。

權限 **公開**

請求 JSON

```json
{
  "refresh_token": "example_refresh_token"
}
```

**200** 工作階段已更新

```json
{
  "token_type": "Bearer",
  "access_token": "example_new_access_token",
  "access_expires_at": "2027-01-11T02:34:00Z",
  "refresh_token": "example_new_refresh_token",
  "refresh_expires_at": "2027-02-10T02:04:00Z",
  "user": {
    "user_id": "9dd1a61b-5379-4dca-923f-4b4be53d2178",
    "role": "member",
    "email": null
  }
}
```

**401** `REFRESH_INVALID`

#### `POST /auth/logout` · 登出目前裝置

撤銷目前工作階段。

權限 **已登入**

**204** 已登出

**403** `ACCOUNT_DISABLED`

#### `GET /me` · 取得目前使用者

供 App 啟動或恢復時確認登入狀態與角色。`email` 為本人已驗證的完整地址或 `null`。

權限 **已登入**

**200** 目前使用者

```json
{
  "user_id": "9dd1a61b-5379-4dca-923f-4b4be53d2178",
  "role": "member",
  "email": null
}
```

**403** `ACCOUNT_DISABLED`

### 通知

#### `GET /me/notifications` · 讀取收件匣

權限 **已登入**。依 `created_at` 及 `notification_id` 由新到舊。可帶 `cursor`、`limit`（預設 50，最多 100）、`unread_only`（預設 false）。游標綁定帳號與篩選條件。

**200** 回傳 `{items, next_cursor}`。每個項目含 `data`（`NotificationData`）、`created_at`、`read_at`、`expires_at`；後兩個時間可為 `null`。過期時間表示行動可能已截止，歷史通知仍可查閱至清理期限。

對應資料仍在時，地震通知可附 `summary` 的 `magnitude` 與 `taipei_intensity`（沒有臺北市震度時為 `null`），公告通知附 `announcement_line`，評分通知附 `shelter_name`。改道摘要使用 `data.reason`。

#### `POST /me/notifications/read` · 標記已讀

權限 **已登入**。JSON `{ "notification_ids": ["fa709e52-8b42-4565-a94a-664bcd3bd244"] }`，最多 100 個 UUID。只標記本人尚未讀取的項目，其他 ID 忽略。重送不改變原已讀時間。

**204** 已標記。

#### `GET /me/notification-settings` · 讀取通知設定

權限 **已登入**。**200** 回傳 `{email, email_verified, email_earthquake, email_route_changed}`。`email` 是遮蔽的地址或 `null`。

#### `PUT /me/notification-settings` · 更新通知設定

權限 **已登入**。JSON `{ "email_earthquake": true, "email_route_changed": false }`，兩個欄位皆為布林值且必填。兩類預設關閉。**200** 回傳與 GET 相同的設定。**409** `EMAIL_UNAVAILABLE` 表示 Google 帳號沒有已驗證地址，無法開啟 Email 通知。

### 事件

#### `GET /events/active` · 取得目前演練事件

回傳目前事件、固定的路網與名冊版本、路線狀態版本及本次演練參數。

權限 **已登入**

**200** 目前演練事件

```json
{
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "mode": "drill",
  "title": "臺北市避難演練",
  "starts_at": "2027-01-11T01:30:00Z",
  "ends_at": "2027-01-11T05:00:00Z",
  "graph_version": "osm-demo-20270111",
  "catalog_version": "shelters-demo-20270111",
  "routing_revision": 12,
  "earthquake_id": null,
  "notice": "演練中。路線與場所狀態為演練資料，不代表現場狀況。",
  "policy": {
    "crowd_level_5_threshold": 3,
    "crowd_window_seconds": 900,
    "rating_window_seconds": 1800,
    "route_lifetime_seconds": 3600,
    "congestion_ttl_seconds": 1800,
    "congestion_multiplier": 2,
    "route_poll_seconds": 15,
    "road_congestion_high_multiplier": 2.5,
    "road_congestion_reporter_threshold": 2,
    "road_congestion_level_threshold": 4,
    "arrival_radius_m": 75,
    "departure_radius_m": 120,
    "gps_max_accuracy_m": 30,
    "gps_max_age_seconds": 60,
    "gps_min_sample_gap_seconds": 5
  }
}
```

**404** `NO_ACTIVE_EVENT`

#### `GET /events/{event_id}/announcements` · 讀取事件公告

由新到舊分頁，事件結束後仍可讀取。裝置重新連線或由通知開啟時，可透過此列表查詢。

權限 **已登入**

請求範例 `GET /events/5666f19d-0527-40c6-a120-7f717ed34666/announcements?announcement_id=2d93b9da-9e70-42fd-a529-e1dd576a3c48`

| 查詢參數 | 必填 | 說明 |
|---|---|---|
| `limit` | 否 | 每頁筆數。 預設 50；1 至 100 |
| `cursor` | 否 | 前次回傳的 next_cursor。 |
| `announcement_id` | 否 | 選填，直接讀取一筆指定公告。 |

**200** 公告列表

```json
{
  "items": [
    {
      "announcement_id": "2d93b9da-9e70-42fd-a529-e1dd576a3c48",
      "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
      "title": "演練路線異動",
      "body": "演練中路段狀態已更新，請開啟 App 查看目前路線。",
      "published_at": "2027-01-11T02:07:00Z"
    }
  ],
  "next_cursor": null
}
```

### 地震

#### `GET /earthquakes` · 查詢氣象署地震報告

依發震時間由新到舊回傳同步結果。taipei_only 為 true 時只列氣象署有回報臺北市震度大於 0 的地震。

權限 **已登入**

請求範例 `GET /earthquakes?taipei_only=true&limit=50`

| 查詢參數 | 必填 | 說明 |
|---|---|---|
| `taipei_only` | 否 | 只顯示臺北市有感報告。 預設 False |
| `limit` | 否 | 每頁筆數。 預設 50；1 至 100 |
| `cursor` | 否 | 前次回傳的 next_cursor。 |

**200** 地震報告列表

```json
{
  "items": [
    {
      "earthquake_id": "352d5c40-e9f7-465a-8672-b9660b521d25",
      "source": "CWA",
      "source_dataset": "E-A0015-001",
      "source_report_no": "116001",
      "source_url": null,
      "occurred_at": "2027-01-11T01:55:00Z",
      "issued_at": "2027-01-11T01:58:00Z",
      "synced_at": "2027-01-11T01:59:00Z",
      "version": 1,
      "epicenter": {
        "lat": 24.12,
        "lon": 121.75
      },
      "location_text": "臺灣東部海域（範例）",
      "magnitude": 5.1,
      "magnitude_type": "ML",
      "depth_km": 22.4,
      "intensities": [
        {
          "area": "花蓮縣地區",
          "county": "花蓮縣",
          "intensity": "4"
        },
        {
          "area": "臺北市地區",
          "county": "臺北市",
          "intensity": "2"
        }
      ]
    }
  ],
  "next_cursor": null,
  "last_complete_sync_at": "2027-01-11T02:04:00Z",
  "sync_status": "fresh"
}
```

#### `GET /earthquakes/{earthquake_id}` · 取得地震報告明細

包含發震時間、震央、規模、深度、各地區震度及來源。可用於地震報告通知開啟頁。

權限 **已登入**

請求範例 `GET /earthquakes/352d5c40-e9f7-465a-8672-b9660b521d25`

**200** 地震報告明細

```json
{
  "earthquake_id": "352d5c40-e9f7-465a-8672-b9660b521d25",
  "source": "CWA",
  "source_dataset": "E-A0015-001",
  "source_report_no": "116001",
  "source_url": null,
  "occurred_at": "2027-01-11T01:55:00Z",
  "issued_at": "2027-01-11T01:58:00Z",
  "synced_at": "2027-01-11T01:59:00Z",
  "version": 1,
  "epicenter": {
    "lat": 24.12,
    "lon": 121.75
  },
  "location_text": "臺灣東部海域（範例）",
  "magnitude": 5.1,
  "magnitude_type": "ML",
  "depth_km": 22.4,
  "intensities": [
    {
      "area": "花蓮縣地區",
      "county": "花蓮縣",
      "intensity": "4"
    },
    {
      "area": "臺北市地區",
      "county": "臺北市",
      "intensity": "2"
    }
  ]
}
```

### 場所

#### `GET /shelters` · 查詢演練場所

依行政區選填篩選，回傳場所狀態及是否可選為導航目的地。首次請求省略游標。

權限 **已登入**

請求範例 `GET /shelters?event_id=5666f19d-0527-40c6-a120-7f717ed34666&limit=50`

| 查詢參數 | 必填 | 說明 |
|---|---|---|
| `event_id` | 是 | 目前演練事件 ID。 |
| `district` | 否 | 臺北市行政區。 |
| `limit` | 否 | 每頁筆數。 預設 50；1 至 100 |
| `cursor` | 否 | 前次回傳的 next_cursor。 |

**200** 場所列表

```json
{
  "items": [
    {
      "shelter_id": "drill-shelter-01",
      "name": "演練場所 A",
      "district": "大安區",
      "location": {
        "lat": 25.0426,
        "lon": 121.5348
      },
      "operational_status": "open",
      "status_source": "drill",
      "crowd_status": "unknown",
      "navigation_enabled": true,
      "navigation_disabled_reason": null,
      "entrance_step_free": "unknown",
      "status_updated_at": "2027-01-11T02:04:00Z",
      "entrance": {
        "location": {
          "lat": 25.0426,
          "lon": 121.5348
        },
        "stairs": "unknown",
        "verification": "map_reference",
        "source": "OSM 演練入口",
        "verified_at": null
      },
      "kind": "shelter",
      "opening": null
    }
  ],
  "next_cursor": null,
  "routing_revision": 12
}
```

**409** `EVENT_NOT_ACTIVE`

#### `GET /shelters/{shelter_id}/occupancy` · 查詢避難所在場帳號與擁擠統計

回傳已到達尚未離開的 App 帳號數、1–5 級彙總及目前推薦狀態。

權限 **已登入**

請求範例 `GET /shelters/drill-shelter-01/occupancy?event_id=5666f19d-0527-40c6-a120-7f717ed34666`

| 查詢參數 | 必填 | 說明 |
|---|---|---|
| `event_id` | 是 | 目前演練事件 ID。 |

**200** 場所即時統計

```json
{
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "shelter_id": "drill-shelter-01",
  "active_app_users": 4,
  "rating_counts": {
    "level_1": 0,
    "level_2": 0,
    "level_3": 0,
    "level_4": 0,
    "level_5": 3
  },
  "rating_window_started_at": "2027-01-11T01:55:00Z",
  "crowd_status": "paused",
  "navigation_enabled": false,
  "routing_revision": 13,
  "as_of": "2027-01-11T02:10:00Z"
}
```

**409** `EVENT_NOT_ACTIVE`

### 導航

#### `POST /routes` · 建立 App 內步行路線或重算

省略目的地時選最近的可導航場所。重算帶目前位置與 previous_route_id；成功後才取代舊路線。

權限 **已登入** · 需 `Idempotency-Key`

請求 JSON

```json
{
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "origin": {
    "lat": 25.0422,
    "lon": 121.5354
  }
}
```

**201** 已建立路線

```json
{
  "route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "shelter_id": "drill-shelter-01",
  "shelter_name": "演練場所 A",
  "graph_version": "osm-demo-20270111",
  "routing_revision": 12,
  "status": "active",
  "reroute_reason": null,
  "check_in_id": null,
  "distance_m": 88.5,
  "duration_seconds": 74,
  "geometry": {
    "type": "LineString",
    "coordinates": [
      [
        121.5354,
        25.0422
      ],
      [
        121.5348,
        25.0426
      ]
    ]
  },
  "steps": [
    {
      "name": "演練步道",
      "start": {
        "lat": 25.0422,
        "lon": 121.5354
      },
      "maneuver": "depart",
      "distance_m": 88.5,
      "edge_ids": [
        "sample-edge-01"
      ],
      "has_stairs": false
    }
  ],
  "warnings": [
    "入口條件待查核。"
  ],
  "attribution": "© OpenStreetMap contributors",
  "created_at": "2027-01-11T02:04:00Z",
  "valid_until": "2027-01-11T03:04:00Z"
}
```

**409** `EVENT_NOT_ACTIVE`、`DESTINATION_UNAVAILABLE`、`NO_ROUTE`、`ROUTE_NOT_ACTIVE`、`ROUTING_STATE_CHANGED`、`IDEMPOTENCY_KEY_REUSED`、`REQUEST_IN_PROGRESS`

**422** `OUTSIDE_TAIPEI`

#### `GET /routes/{route_id}` · 取得本人的路線及目前狀態

原路線幾何會保留。App 依 status 判斷是否繼續顯示既有路線或提示改道。

權限 **已登入**

請求範例 `GET /routes/7cbd4486-dc72-4f1a-8616-8e44af268546`

**200** 目前路線狀態

```json
{
  "route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "shelter_id": "drill-shelter-01",
  "shelter_name": "演練場所 A",
  "graph_version": "osm-demo-20270111",
  "routing_revision": 13,
  "status": "reroute_required",
  "reroute_reason": "road_closed",
  "check_in_id": null,
  "distance_m": 88.5,
  "duration_seconds": 74,
  "geometry": {
    "type": "LineString",
    "coordinates": [
      [
        121.5354,
        25.0422
      ],
      [
        121.5348,
        25.0426
      ]
    ]
  },
  "steps": [
    {
      "name": "演練步道",
      "start": {
        "lat": 25.0422,
        "lon": 121.5354
      },
      "maneuver": "depart",
      "distance_m": 88.5,
      "edge_ids": [
        "sample-edge-01"
      ],
      "has_stairs": false
    }
  ],
  "warnings": [
    "入口條件待查核。"
  ],
  "attribution": "© OpenStreetMap contributors",
  "created_at": "2027-01-11T02:04:00Z",
  "valid_until": "2027-01-11T03:04:00Z"
}
```

### 報到

#### `POST /check-ins` · GPS 或手動報到

從本人路線取得事件與場所。GPS 報到須提供兩筆定位。建立報到、完成路線及排入評分通知使用同一交易。

權限 **已登入** · 需 `Idempotency-Key`

請求 JSON

```json
{
  "route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546",
  "method": "manual"
}
```

**201** 首次報到

```json
{
  "check_in_id": "a63a973e-9440-4a72-b956-b28217b9d78f",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546",
  "shelter_id": "drill-shelter-01",
  "shelter_name": "演練場所 A",
  "checked_in_at": "2027-01-11T02:06:00Z",
  "arrival_method": "manual",
  "status": "present",
  "departed_at": null,
  "departure_method": null,
  "rating_deadline": "2027-01-11T02:36:00Z",
  "rating_level": null
}
```

**200** 此路線已報到或同一場所已有在場紀錄，回傳相同資料結構。

**409** `EVENT_NOT_ACTIVE`、`ROUTE_NOT_ACTIVE`、`ACTIVE_PRESENCE_EXISTS`、`IDEMPOTENCY_KEY_REUSED`、`REQUEST_IN_PROGRESS`

**422** `GPS_FIX_INVALID`、`GPS_OUTSIDE_ARRIVAL_ZONE`

#### `GET /me/presence` · 找回本人目前在場紀錄

供 App 重開或換裝置後恢復離場畫面。沒有在場紀錄時 check_in 為 null。

權限 **已登入**

請求範例 `GET /me/presence?event_id=5666f19d-0527-40c6-a120-7f717ed34666`

| 查詢參數 | 必填 | 說明 |
|---|---|---|
| `event_id` | 是 | 目前演練事件 ID。 |

**200** 本人目前在場狀態

```json
{
  "check_in": {
    "check_in_id": "a63a973e-9440-4a72-b956-b28217b9d78f",
    "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
    "route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546",
    "shelter_id": "drill-shelter-01",
    "shelter_name": "演練場所 A",
    "checked_in_at": "2027-01-11T02:06:00Z",
    "arrival_method": "manual",
    "status": "present",
    "departed_at": null,
    "departure_method": null,
    "rating_deadline": "2027-01-11T02:36:00Z",
    "rating_level": null
  }
}
```

#### `GET /check-ins/{check_in_id}` · 查詢本人報到與評分

由通知進入評分頁或重開 App 時，用此資源確認是否已評分及截止時間。

權限 **已登入**

請求範例 `GET /check-ins/a63a973e-9440-4a72-b956-b28217b9d78f`

**200** 目前報到

```json
{
  "check_in_id": "a63a973e-9440-4a72-b956-b28217b9d78f",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546",
  "shelter_id": "drill-shelter-01",
  "shelter_name": "演練場所 A",
  "checked_in_at": "2027-01-11T02:06:00Z",
  "arrival_method": "manual",
  "status": "present",
  "departed_at": null,
  "departure_method": null,
  "rating_deadline": "2027-01-11T02:36:00Z",
  "rating_level": null
}
```

#### `PUT /check-ins/{check_in_id}/departure` · GPS 或手動離場

本人可結束在場紀錄。GPS 離場須提供兩筆定位。已離場時回傳已記錄的離場狀態。

權限 **已登入**

請求範例 `PUT /check-ins/a63a973e-9440-4a72-b956-b28217b9d78f/departure`

請求 JSON

```json
{
  "method": "manual"
}
```

**200** 離場已記錄

```json
{
  "check_in_id": "a63a973e-9440-4a72-b956-b28217b9d78f",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546",
  "shelter_id": "drill-shelter-01",
  "shelter_name": "演練場所 A",
  "checked_in_at": "2027-01-11T02:06:00Z",
  "arrival_method": "manual",
  "status": "departed",
  "departed_at": "2027-01-11T02:18:00Z",
  "departure_method": "manual",
  "rating_deadline": "2027-01-11T02:36:00Z",
  "rating_level": null
}
```

**422** `GPS_FIX_INVALID`、`GPS_INSIDE_DEPARTURE_ZONE`

#### `PUT /check-ins/{check_in_id}/crowd-rating` · 送出擁擠度

提交 1 到 5 級。每筆報到只接受一個分數；相同分數重送回 200。

權限 **已登入**

請求範例 `PUT /check-ins/a63a973e-9440-4a72-b956-b28217b9d78f/crowd-rating`

請求 JSON

```json
{
  "level": 5
}
```

**200** 評分已記錄

```json
{
  "check_in_id": "a63a973e-9440-4a72-b956-b28217b9d78f",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "route_id": "7cbd4486-dc72-4f1a-8616-8e44af268546",
  "shelter_id": "drill-shelter-01",
  "shelter_name": "演練場所 A",
  "checked_in_at": "2027-01-11T02:06:00Z",
  "arrival_method": "manual",
  "status": "present",
  "departed_at": null,
  "departure_method": null,
  "rating_deadline": "2027-01-11T02:36:00Z",
  "rating_level": 5
}
```

**409** `RATING_WINDOW_CLOSED`、`RATING_ALREADY_SUBMITTED`

### 路況

#### `GET /road-segments/nearby` · 找出地圖點選位置附近路段

以點到路段幾何的距離由近至遠回傳 60 公尺內的步行路段，由使用者選定後再回報。

權限 **已登入**

請求範例 `GET /road-segments/nearby?event_id=5666f19d-0527-40c6-a120-7f717ed34666&graph_version=osm-demo-20270111&lat=25.0422&lon=121.5354`

| 查詢參數 | 必填 | 說明 |
|---|---|---|
| `event_id` | 是 | 目前演練事件 ID。 |
| `graph_version` | 是 | 事件固定的路網版本。 |
| `lat` | 是 | 點選緯度。 -90 至 90 |
| `lon` | 是 | 點選經度。 -180 至 180 |
| `limit` | 否 | 最多候選數。 預設 5；1 至 10 |

**200** 候選路段

```json
{
  "graph_version": "osm-demo-20270111",
  "items": [
    {
      "edge_id": "sample-edge-01",
      "name": "演練步道",
      "distance_m": 0,
      "matched_location": {
        "lat": 25.0422,
        "lon": 121.5354
      },
      "geometry": {
        "type": "LineString",
        "coordinates": [
          [
            121.5354,
            25.0422
          ],
          [
            121.5348,
            25.0426
          ]
        ]
      }
    }
  ]
}
```

**409** `EVENT_NOT_ACTIVE`、`GRAPH_VERSION_MISMATCH`

**422** `OUTSIDE_TAIPEI`

#### `GET /road-segments/{edge_id}` · 依路段 ID 取得名稱與幾何

權限 **已登入**

請求範例 `GET /road-segments/sample-edge-01?event_id=5666f19d-0527-40c6-a120-7f717ed34666&graph_version=osm-demo-20270111`

| 查詢參數 | 必填 | 說明 |
|---|---|---|
| `event_id` | 是 | 目前演練事件 ID。 |
| `graph_version` | 是 | 事件固定的路網版本。 |

**200** `RoadSegmentDetail`。以下欄位皆必填，不接受額外欄位。`length_m` 為大於或等於零的公尺數，四捨五入至小數點後一位。`geometry` 為 GeoJSON `LineString`。

```json
{
  "graph_version": "osm-demo-20270111",
  "edge_id": "sample-edge-01",
  "name": "演練步道",
  "length_m": 75.0,
  "geometry": {
    "type": "LineString",
    "coordinates": [
      [
        121.5354,
        25.0422
      ],
      [
        121.5348,
        25.0426
      ]
    ]
  }
}
```

**404** `NOT_FOUND`（路網中沒有該路段，或該路段不可步行）

**409** `EVENT_NOT_ACTIVE`、`GRAPH_VERSION_MISMATCH`

OSM 路段 ID 以 `osm-w` 開頭，因此不會是 `nearby`。FastAPI 須先宣告 `/road-segments/nearby`，再宣告 `/road-segments/{edge_id}`。

#### `POST /road-reports` · 回報道路封閉或擁擠

封閉與擁擠均須審核。擁擠須送 1–5 級，可附 GPS fix 由後端核對選定路段。短時間重複送出回傳既有回報。

權限 **已登入** · 需 `Idempotency-Key`

請求 JSON

```json
{
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "graph_version": "osm-demo-20270111",
  "edge_id": "sample-edge-01",
  "kind": "closure",
  "observed_at": "2027-01-11T02:04:00Z",
  "note": "演練設定的路障"
}
```

**201** 已建立待審核回報

```json
{
  "report_id": "550b0195-d3e1-4726-adda-dbb38c5fa7a1",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "graph_version": "osm-demo-20270111",
  "edge_id": "sample-edge-01",
  "kind": "closure",
  "congestion_level": null,
  "status": "pending",
  "observed_at": "2027-01-11T02:04:00Z",
  "created_at": "2027-01-11T02:04:00Z",
  "version": 1,
  "expires_at": null
}
```

**200** 符合重複回報條件，回傳相同資料結構。

**409** `EVENT_NOT_ACTIVE`、`GRAPH_VERSION_MISMATCH`、`IDEMPOTENCY_KEY_REUSED`、`REQUEST_IN_PROGRESS`

**422** `GPS_FIX_INVALID`、`GPS_EDGE_MISMATCH`、`OUTSIDE_TAIPEI`

#### `GET /road-reports/{report_id}` · 查詢本人的路況回報

回傳目前審核狀態。

權限 **已登入**

請求範例 `GET /road-reports/550b0195-d3e1-4726-adda-dbb38c5fa7a1`

**200** 回報狀態

```json
{
  "report_id": "550b0195-d3e1-4726-adda-dbb38c5fa7a1",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "graph_version": "osm-demo-20270111",
  "edge_id": "sample-edge-01",
  "kind": "closure",
  "congestion_level": null,
  "status": "pending",
  "observed_at": "2027-01-11T02:04:00Z",
  "created_at": "2027-01-11T02:04:00Z",
  "version": 1,
  "expires_at": null
}
```

#### `GET /road-segments/{edge_id}/traffic` · 查詢道路災情和動態權重

回傳有效確認封閉筆數、各擁擠級距帳號數及生效路段權重。封閉路段的 weight_multiplier 為 null。

權限 **已登入**

請求範例 `GET /road-segments/sample-edge-01/traffic?event_id=5666f19d-0527-40c6-a120-7f717ed34666&graph_version=osm-demo-20270111`

| 查詢參數 | 必填 | 說明 |
|---|---|---|
| `event_id` | 是 | 目前演練事件 ID。 |
| `graph_version` | 是 | 事件固定的路網版本。 |

**200** 路段目前狀態

```json
{
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "graph_version": "osm-demo-20270111",
  "edge_id": "sample-edge-01",
  "status": "congested",
  "confirmed_closure_count": 0,
  "congestion_counts": {
    "level_1": 0,
    "level_2": 0,
    "level_3": 0,
    "level_4": 1,
    "level_5": 1
  },
  "effective_congestion_level": 5,
  "weight_multiplier": 2.5,
  "routing_revision": 13,
  "as_of": "2027-01-11T02:04:00Z"
}
```

**409** `EVENT_NOT_ACTIVE`、`GRAPH_VERSION_MISMATCH`

### 管理

#### `GET /admin/road-reports` · 列出待審核路況

管理員依事件及選填的審核狀態查詢，預設回傳待審核回報。

權限 **管理員**

請求範例 `GET /admin/road-reports?event_id=5666f19d-0527-40c6-a120-7f717ed34666&status=pending`

| 查詢參數 | 必填 | 說明 |
|---|---|---|
| `event_id` | 是 | 目前演練事件 ID。 |
| `status` | 否 | 審核狀態。 預設 pending |
| `limit` | 否 | 每頁筆數。 預設 50；1 至 100 |
| `cursor` | 否 | 前次回傳的 next_cursor。 |

**200** 管理端回報列表

```json
{
  "items": [
    {
      "report_id": "550b0195-d3e1-4726-adda-dbb38c5fa7a1",
      "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
      "graph_version": "osm-demo-20270111",
      "edge_id": "sample-edge-01",
      "kind": "closure",
      "congestion_level": null,
      "status": "pending",
      "observed_at": "2027-01-11T02:04:00Z",
      "created_at": "2027-01-11T02:04:00Z",
      "version": 1,
      "expires_at": null,
      "note": "演練設定的路障",
      "review_reason": null
    }
  ],
  "next_cursor": null
}
```

#### `PATCH /admin/road-reports/{report_id}` · 確認、駁回或解除路況

用 expected_version 防止多人審核覆寫。有效路況有變時更新 routing_revision 並通知受影響使用者。

權限 **管理員**

請求範例 `PATCH /admin/road-reports/550b0195-d3e1-4726-adda-dbb38c5fa7a1`

請求 JSON

```json
{
  "status": "confirmed",
  "expected_version": 1,
  "reason": "演練查核完成"
}
```

**200** 審核完成

```json
{
  "report_id": "550b0195-d3e1-4726-adda-dbb38c5fa7a1",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "graph_version": "osm-demo-20270111",
  "edge_id": "sample-edge-01",
  "kind": "closure",
  "congestion_level": null,
  "status": "confirmed",
  "observed_at": "2027-01-11T02:04:00Z",
  "created_at": "2027-01-11T02:04:00Z",
  "version": 2,
  "expires_at": null,
  "note": "演練設定的路障",
  "review_reason": "演練查核完成"
}
```

**409** `EVENT_NOT_ACTIVE`、`INVALID_TRANSITION`、`VERSION_CONFLICT`

#### `PATCH /admin/shelters/{shelter_id}/crowd-override` · 人工調整場所擁擠狀態

暫停、解除擁擠限制或回到自動判斷。變更會留下操作者、時間、期限及理由。

權限 **管理員**

請求範例 `PATCH /admin/shelters/drill-shelter-01/crowd-override`

請求 JSON

```json
{
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "action": "force_pause",
  "expires_at": "2027-01-11T02:19:00Z",
  "reason": "演練中暫停引導"
}
```

**200** 已更新場所擁擠設定

```json
{
  "shelter": {
    "shelter_id": "drill-shelter-01",
    "name": "演練場所 A",
    "district": "大安區",
    "location": {
      "lat": 25.0426,
      "lon": 121.5348
    },
    "operational_status": "open",
    "status_source": "drill",
    "crowd_status": "paused",
    "navigation_enabled": false,
    "navigation_disabled_reason": "crowd_paused",
    "entrance_step_free": "unknown",
    "status_updated_at": "2027-01-11T02:04:00Z",
    "entrance": {
      "location": {
        "lat": 25.0426,
        "lon": 121.5348
      },
      "stairs": "unknown",
      "verification": "map_reference",
      "source": "OSM 演練入口",
      "verified_at": null
    },
    "kind": "shelter",
    "opening": null
  },
  "action": "force_pause",
  "expires_at": "2027-01-11T02:19:00Z",
  "routing_revision": 13
}
```

**409** `EVENT_NOT_ACTIVE`

#### `POST /admin/events/{event_id}/announcements` · 發布事件公告

建立 App 公告，並寫入事件中有在途路線或仍在場帳號的收件匣。演練與真實事件都可使用；標題與內容不得寫成地震警報或官方指示，含「警報、警訊、疏散令、官方、地震速報、政府命令、市府命令、消防局命令、請立即撤離」中任一用語，或以政府、市府、消防局為主體發布命令、指示時，回 422 `ANNOUNCEMENT_LOOKS_OFFICIAL`。檢查時會正規化字元並忽略標點與空格。

權限 **管理員** · 需 `Idempotency-Key`

請求範例 `POST /admin/events/5666f19d-0527-40c6-a120-7f717ed34666/announcements`

請求 JSON

```json
{
  "title": "演練路線異動",
  "body": "演練中路段狀態已更新，請開啟 App 查看目前路線。"
}
```

**201** 公告已發佈

```json
{
  "announcement_id": "2d93b9da-9e70-42fd-a529-e1dd576a3c48",
  "event_id": "5666f19d-0527-40c6-a120-7f717ed34666",
  "title": "演練路線異動",
  "body": "演練中路段狀態已更新，請開啟 App 查看目前路線。",
  "published_at": "2027-01-11T02:07:00Z"
}
```

**409** `EVENT_NOT_ACTIVE`、`IDEMPOTENCY_KEY_REUSED`、`REQUEST_IN_PROGRESS`

**422** `VALIDATION_ERROR`、`ANNOUNCEMENT_LOOKS_OFFICIAL`

#### `POST /admin/events` · 開始演練或真實事件

同一時間只有一個進行中事件。真實事件只能在氣象署報告同步後由管理員手動開始，須指定 earthquake_id；同步本身不會自動開始事件。真實事件開始時室內收容處所一律 opening_unconfirmed，等管理員依官方公告設定開設。可選 `districts` 或 `shelter_ids`（兩者合併選取，皆省略時涵蓋全市），只納入當下名冊符合的場所。排定的事件時間不得重疊。

權限 **管理員** · 需 `Idempotency-Key`

請求 JSON

```json
{
  "mode": "real",
  "title": "地震後分流（真實事件）",
  "earthquake_id": "352d5c40-e9f7-465a-8672-b9660b521d25",
  "starts_at": null,
  "ends_at": null,
  "reason": "氣象署報告臺北市震度 5 弱，依值班程序開始分流"
}
```

**201** 已開始事件

```json
{
  "event_id": "0b7f3c2e-3f4a-4d55-9b0e-6f1d2c3b4a59",
  "mode": "real",
  "title": "地震後分流（真實事件）",
  "starts_at": "2027-03-02T03:05:00Z",
  "ends_at": null,
  "graph_version": "osm-20270215",
  "catalog_version": "shelters-20270201",
  "routing_revision": 0,
  "earthquake_id": "352d5c40-e9f7-465a-8672-b9660b521d25",
  "notice": "依使用者回報，未經官方查證。請以防災臺北、廣播與 119 指示為準；目前只導向室外空曠處。",
  "policy": {
    "crowd_level_5_threshold": 3,
    "crowd_window_seconds": 900,
    "rating_window_seconds": 1800,
    "route_lifetime_seconds": 3600,
    "congestion_ttl_seconds": 1800,
    "congestion_multiplier": 2,
    "route_poll_seconds": 15,
    "road_congestion_high_multiplier": 2.5,
    "road_congestion_reporter_threshold": 2,
    "road_congestion_level_threshold": 4,
    "arrival_radius_m": 75,
    "departure_radius_m": 120,
    "gps_max_accuracy_m": 30,
    "gps_max_age_seconds": 60,
    "gps_min_sample_gap_seconds": 5
  }
}
```

**404** `NOT_FOUND`

**409** `EVENT_ALREADY_ACTIVE`、`IDEMPOTENCY_KEY_REUSED`、`REQUEST_IN_PROGRESS`

**422** `VALIDATION_ERROR`

#### `POST /admin/events/{event_id}/end` · 結束事件

把 ends_at 設為現在。進行中路線轉為 expired，未離場的報到以 event_ended 收尾。重送已結束的事件回 200 與原結果。

權限 **管理員**

請求 JSON

```json
{
  "reason": "官方宣布收容處所撤除，結束分流"
}
```

**200** 事件已結束

```json
{
  "event_id": "0b7f3c2e-3f4a-4d55-9b0e-6f1d2c3b4a59",
  "mode": "real",
  "title": "地震後分流（真實事件）",
  "starts_at": "2027-03-02T03:05:00Z",
  "ends_at": "2027-03-02T09:00:00Z",
  "graph_version": "osm-20270215",
  "catalog_version": "shelters-20270201",
  "routing_revision": 41,
  "earthquake_id": "352d5c40-e9f7-465a-8672-b9660b521d25",
  "notice": "依使用者回報，未經官方查證。請以防災臺北、廣播與 119 指示為準；目前只導向室外空曠處。",
  "policy": {
    "crowd_level_5_threshold": 3,
    "crowd_window_seconds": 900,
    "rating_window_seconds": 1800,
    "route_lifetime_seconds": 3600,
    "congestion_ttl_seconds": 1800,
    "congestion_multiplier": 2,
    "route_poll_seconds": 15,
    "road_congestion_high_multiplier": 2.5,
    "road_congestion_reporter_threshold": 2,
    "road_congestion_level_threshold": 4,
    "arrival_radius_m": 75,
    "departure_radius_m": 120,
    "gps_max_accuracy_m": 30,
    "gps_max_age_seconds": 60,
    "gps_min_sample_gap_seconds": 5
  }
}
```

**404** `NOT_FOUND`

**409** `EVENT_NOT_ACTIVE`（尚未開始）

#### `PUT /admin/shelters/{shelter_id}/opening` · 依官方公告設定室內收容處所開設狀態

只適用 kind=shelter。記錄公告來源、網址與發布時間；status=unknown 時清除依據，場所回到 opening_unconfirmed。變更會更新 routing_revision，並留下操作者、時間與理由。

權限 **管理員**

請求 JSON

```json
{
  "event_id": "0b7f3c2e-3f4a-4d55-9b0e-6f1d2c3b4a59",
  "status": "open",
  "basis_source": "大安區公所公告（範例）",
  "basis_url": null,
  "basis_published_at": "2027-03-02T03:10:00Z",
  "expected_version": null,
  "reason": "區公所公告開設"
}
```

**200** 已更新開設狀態

```json
{
  "shelter": {
    "shelter_id": "SA106-0033",
    "name": "國立臺北教育大學",
    "district": "大安區",
    "location": {
      "lat": 25.023176,
      "lon": 121.545055
    },
    "operational_status": "open",
    "status_source": "official_notice",
    "crowd_status": "unknown",
    "navigation_enabled": true,
    "navigation_disabled_reason": null,
    "entrance_step_free": "unknown",
    "status_updated_at": "2027-03-02T03:20:00Z",
    "entrance": null,
    "kind": "shelter",
    "opening": {
      "status": "open",
      "basis_source": "大安區公所公告（範例）",
      "basis_url": null,
      "basis_published_at": "2027-03-02T03:10:00Z",
      "set_at": "2027-03-02T03:20:00Z",
      "version": 1
    }
  },
  "routing_revision": 7
}
```

**404** `NOT_FOUND`

**409** `EVENT_NOT_ACTIVE`、`VERSION_CONFLICT`

**422** `VALIDATION_ERROR`、`OPENING_NOT_APPLICABLE`

#### `GET /admin/users` · 查詢帳號與角色

管理員依帳號 ID、角色或狀態篩選。

權限 **管理員**

請求範例 `GET /admin/users?role=member&status=active`

| 查詢參數 | 必填 | 說明 |
|---|---|---|
| `user_id` | 否 | 依安行帳號 ID 篩選。 |
| `role` | 否 | 依角色篩選。 |
| `status` | 否 | 依帳號狀態篩選。 |
| `limit` | 否 | 每頁筆數。 預設 50；1 至 100 |
| `cursor` | 否 | 前次回傳的 next_cursor。 |

**200** 帳號列表

```json
{
  "items": [
    {
      "user_id": "9dd1a61b-5379-4dca-923f-4b4be53d2178",
      "role": "member",
      "status": "active",
      "version": 1
    }
  ],
  "next_cursor": null
}
```

#### `PATCH /admin/users/{user_id}/access` · 設定帳號狀態與管理角色

設定 member 或 admin 及啟用狀態，必須帶目前版本和理由。異動後撤銷受影響帳號的工作階段。

權限 **管理員**

請求範例 `PATCH /admin/users/9dd1a61b-5379-4dca-923f-4b4be53d2178/access`

請求 JSON

```json
{
  "role": "admin",
  "status": "active",
  "expected_version": 1,
  "reason": "新增演練管理人員"
}
```

**200** 帳號權限已更新

```json
{
  "user_id": "9dd1a61b-5379-4dca-923f-4b4be53d2178",
  "role": "admin",
  "status": "active",
  "version": 2
}
```

**409** `VERSION_CONFLICT`、`LAST_ACTIVE_ADMIN`

### 離線與避難卡

#### `GET /offline-bundle` · 下載離線資料包

登入後下載有版本號的場所名冊、目的地與官方指引，App 存在手機上；之後沒有網路或登入過期仍可開啟。不含個人資料、不含路網。帶 If-None-Match 且版本相同時回 304。

權限 **已登入**

**200** 離線資料包

```json
{
  "bundle_version": "bundle-20270201-1",
  "generated_at": "2027-02-01T00:00:00Z",
  "catalog_version": "shelters-20270201",
  "destinations": [
    {
      "shelter_id": "park-10",
      "name": "大安森林公園",
      "district": "大安區",
      "kind": "refuge",
      "location": {
        "lat": 25.0333004,
        "lon": 121.5358429
      },
      "address": null,
      "capacity": 37949,
      "entrance": null
    },
    {
      "shelter_id": "SA106-0033",
      "name": "國立臺北教育大學",
      "district": "大安區",
      "kind": "shelter",
      "location": {
        "lat": 25.023176,
        "lon": 121.545055
      },
      "address": "臺北市大安區和平東路2段134號",
      "capacity": 402,
      "entrance": null
    }
  ],
  "guidance": {
    "during_shaking": "趴下、掩護、穩住，就地保護頭頸，不要往外跑。",
    "after_shaking": "搖晃停止後，依官方指示（防災臺北、廣播、119）判斷是否離開建物。",
    "refuge": "需要離開建物時，先到室外空曠處，遠離建物、招牌、玻璃與電線。",
    "shelter": "收容處所由區公所決定是否開設，請依官方公告前往；名冊不代表已開設或有空位。"
  },
  "contacts": [
    {
      "label": "消防、救護",
      "number": "119"
    },
    {
      "label": "警察",
      "number": "110"
    }
  ],
  "notices": [
    "名冊容量是規劃值，不是即時空位；收容處所開設由區公所決定。"
  ],
  "attribution": "場所：臺北市教育局避難收容處所一覽表、公園處防災公園；路網：© OpenStreetMap contributors，ODbL 1.0"
}
```

**304** 版本沒變，App 沿用手機上的資料包。

#### `POST /evacuation-cards` · 計算一個地點的避難卡

回傳最近的室外空曠處與收容處所（只用名冊場所）及步行時間，App 存在手機上離線顯示。伺服器只用位置計算這一次，不保存、日誌不記精確座標；卡片標題與家人集合點只存在手機上，不送出。

權限 **已登入**

請求 JSON

```json
{
  "location": {
    "lat": 25.0262,
    "lon": 121.5434
  }
}
```

**200** 避難卡資料

```json
{
  "generated_at": "2027-02-01T08:00:00Z",
  "catalog_version": "shelters-20270201",
  "graph_version": "osm-20270215",
  "origin_snap_m": 16,
  "speed_mps": 1.2,
  "slow_speed_mps": 0.7,
  "refuge": [
    {
      "shelter_id": "park-10",
      "name": "大安森林公園",
      "district": "大安區",
      "address": null,
      "location": {
        "lat": 25.0333004,
        "lon": 121.5358429
      },
      "capacity": 37949,
      "distance_m": 1468,
      "minutes": 21,
      "minutes_slow": 35,
      "entrance_verified": false
    }
  ],
  "shelter": [
    {
      "shelter_id": "SA106-0033",
      "name": "國立臺北教育大學",
      "district": "大安區",
      "address": "臺北市大安區和平東路2段134號",
      "location": {
        "lat": 25.023176,
        "lon": 121.545055
      },
      "capacity": 402,
      "distance_m": 673,
      "minutes": 10,
      "minutes_slow": 17,
      "entrance_verified": false
    }
  ]
}
```

**409** `NO_ROUTE`

**422** `VALIDATION_ERROR`、`OUTSIDE_TAIPEI`

### 部署

#### `GET /health` · 檢查 API 就緒狀態

供 Linux 健康檢查。資料庫和已設定的路網快照可讀時回 200。

權限 **公開**

**200** 服務就緒

```json
{
  "status": "ready",
  "api_version": "0.4.0"
}
```
