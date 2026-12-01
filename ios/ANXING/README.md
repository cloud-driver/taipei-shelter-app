# 安行 iOS App

用 Xcode 16 或更新版本開啟 `ios/ANXING/ANXING.xcodeproj`，選擇共享 scheme `ANXING`。App 支援 iOS 17 以上的 iPhone，從同一份專案引用本機 `ANXINGKit` 套件。

## 設定 Google 登入

1. 到 Google Cloud Console 設定 OAuth 同意畫面，再建立類型為 **iOS** 的 OAuth 用戶端，Bundle ID 填 `io.github.clouddriver.anxing`。若同意畫面仍在測試階段，將要使用的 Google 帳號加入測試使用者。
2. 將 `ios/ANXING/Config/Local.xcconfig.example` 複製成同目錄的 `Local.xcconfig`。將 Console 提供的用戶端 ID 和 iOS URL scheme 分別填入 `ANXING_GOOGLE_CLIENT_ID` 和 `ANXING_GOOGLE_URL_SCHEME`。這份設定檔已排除於版本控制。
3. 在專案根目錄設定同一個 iOS 用戶端 ID 後啟動後端。將下方的佔位文字換成自己的 ID。

   ```sh
   SHELTER_GOOGLE_CLIENT_IDS='<iOS client ID>' ./start.sh
   ```

App 透過系統瀏覽器工作階段使用 PKCE 登入，僅要求 `openid`，並將 Google ID token 交給後端驗證。後端工作階段儲存在 Keychain。

## 模擬器與預覽

選 iPhone 模擬器並執行 Debug。預設後端為 `http://127.0.0.1:8765/api/v1`。「開發設定」可測試目前輸入的網址，並顯示 API 狀態與版本。儲存不同的後端網址會清除本機工作階段。Release 從建置時的 `ANXING_API_BASE_URL` 讀取網址，預設留空。

SwiftUI 首頁與避難地圖預覽使用 API v0.3 範例。在根目錄執行 `ruby ios/ANXINGKit/Scripts/extract-fixtures.rb` 可重新匯出預覽與套件測試用的 JSON。

### 測試 App 語言

- 在模擬器開啟「設定」▸「App」▸「ANXING」▸「語言」。iOS 17 可直接在「設定」找到「ANXING」。如果沒有語言選項，先在「一般」▸「語言與地區」加入要測試的語言，再回到 App 設定。
- 也可從 Xcode 的 **Product ▸ Scheme ▸ Edit Scheme ▸ Run ▸ Options ▸ App Language** 選擇語言，重新執行 App。
- 分別確認繁體中文、英文、越南文和印尼文的登入、首頁、地圖及路線畫面。首次規劃路線時確認定位權限提示。英、越、印尼文的登入與首頁會顯示翻譯草稿與繁中提示。易讀繁中在網頁避難卡提供。
- 介面字串在 `ANXING/Localizable.xcstrings`，定位權限說明在 `ANXING/InfoPlist.xcstrings`。事件標題與公告、路線警告、未知錯誤碼的訊息與場所名稱沿用後端原文。事件與路線時間仍以臺北時區顯示。

## 地圖與路線

1. 登入後在進行中的演練按「開啟地圖」。地圖載入完整場所名冊，預設只標示可導航場所。開啟「顯示不可導航場所」可查看原因；缺少座標的場所會列在地圖下方。
2. 按「前往最近場所」，或點選場所後按「導航到此」。首次操作會詢問使用 App 期間的定位權限，允許後再按一次。App 每次規劃前取得一筆定位，依演練的準確度與資料時間門檻檢查。定位權限受限時可按「開啟設定」。
3. 演練中可長按地圖設為「手動起點（演練）」，再規劃路線。選「使用目前定位」可清除手動起點。模擬器也可用 **Features ▸ Location**，或執行 `xcrun simctl location booted set '<緯度>,<經度>'` 並填入本次演練自己選定的座標。

地圖顯示路線來源、步行距離、轉向、樓梯提示、預計抵達與有效期限。地圖在前景時依事件的 `route_poll_seconds` 輪詢路線，回到前景會立即查詢。路線暫存在地圖畫面的記憶體中，離線首頁的演練與路線會顯示「需要網路與登入」。

## 測試離線名冊與避難卡

1. 在 iPhone 模擬器連上本機後端並登入。開啟「場所名冊」，確認能按行政區瀏覽、依類型篩選並按名稱搜尋。回首頁後開啟「避難卡」，用模擬定位或長按地圖選點，填寫標題與選填的家人集合點後儲存。
2. 在啟動後端的終端按 Ctrl-C 停止後端，或用 Network Link Conditioner 模擬斷線。退出並重開 App。確認首頁顯示離線模式、名冊版本與更新時間，仍能開啟卡片、名冊、指引與緊急電話。模擬器可檢查電話連結，請用真機確認撥號介面。
3. 離線開啟卡片並選「匯出」。確認「存到相簿」會詢問加入相簿的權限，並可從「分享」取得 PNG。另用「列印」檢查系統列印預覽。在英、越、印尼文各匯出一次，確認圖片含該語言與繁中的翻譯草稿提醒。
4. 恢復後端或網路後回到前景。資料包相同時沿用原版本。有逾期工作階段時，先確認原卡片仍可查看，再用「重新登入」登入同一帳號。
5. 測試登出時先按「取消」確認資料仍在。接著按「登出」並確認畫面顯示「避難卡和離線資料會從這支手機刪除」。確認登出後再以同一帳號登入，資料包會重新下載，原卡片不會還原。以另一帳號重新登入時也會刪除前一個帳號的 App 內資料。使用者已匯出的圖片由相簿或接收端管理。

## 真機聯調

1. 在 Xcode 的「Signing & Capabilities」選擇自己的簽署團隊並選擇 iPhone。執行 Debug。
2. 在後端所在的電腦執行 `cloudflared tunnel --url http://127.0.0.1:8765`。
3. 將指令顯示的 HTTPS 網址貼到 App 的「開發設定」，格式為 `https://….trycloudflare.com/api/v1`。測試連線後儲存網址，再登入。

快速通道每次啟動會換網址，運行期間可從網際網路連入。後端的 `client_ip` 會把經此通道的請求視為來自 `127.0.0.1`，所以各裝置共用同一來源的限流額度。模擬器已用實際 Google 帳號登入成功；真機連線與真機 Keychain 行為仍待驗證。
