# ANXINGKit

安行 iOS App 的共用核心，提供 v0.3 模型、API 用戶端、登入狀態、憑證儲存及安裝 UUID。套件使用 Swift 6 語言模式與嚴格並行檢查，支援 iOS 17 與 macOS 14，執行期使用 Foundation 和 Security。

## 串接方式

- 建立 `APIClient` 時傳入含 `/api/v1` 的後端 Base URL。正式 App 可用 `KeychainTokenStore`，測試可注入 `InMemoryTokenStore` 及自訂 `URLSession`。
- `DeviceIDProvider.deviceID()` 回傳可直接傳給 `GoogleLogin` 的 `UUID`。安裝 ID 以小寫字串儲存，讀到無效值時會重新產生。App 取得 Google ID token 後，組成 `GoogleLogin` 交給 `signIn`。
- `GoogleOAuth` 使用系統瀏覽器和 OAuth PKCE，只要求 `openid` 權限。Google ID token 用於向後端登入，App 只保存後端工作階段憑證。
- `APIClient.authenticationStates()` 回傳 `AsyncStream`。訂閱後會先收到目前的登入狀態，之後可接收登入、登出與自動登出的狀態變更。
- 需登入的請求會自動帶 Bearer token。以目前 token 收到 401 `SESSION_EXPIRED` 時，共用一次刷新，成功後重試原請求一次。若同一工作階段已有其他請求完成刷新，舊 token 晚到的 401 `SESSION_EXPIRED` 或 `AUTH_REQUIRED` 會直接用新 token 重試一次。
- 刷新收到 `REFRESH_INVALID`、目前 token 收到 401 `AUTH_REQUIRED`，或受保護請求收到 403 `ACCOUNT_DISABLED` 時，用戶端會自動切換成 `signedOut`、清除憑證並回傳原本的 `APIError`。403 `FORBIDDEN` 會保持登入。
- `signOut()` 會嘗試以目前 token 通知伺服器，離線或伺服器回錯時仍會清除本機的登入工作階段與憑證。只有 `TokenStore.clear()` 失敗時會回傳該錯誤，記憶體中的工作階段仍會清除。
- 每次新建路操作可直接呼叫 `createRoute(_ input: RouteInput)`。若呼叫端需要在傳輸失敗後重送，先建立 `RouteOperation`，再以同一份操作呼叫 `createRoute(_ operation: RouteOperation)`，可重用原始 body 與 `Idempotency-Key`。
- 若要自行編解碼模型，使用 `ANXINGJSON.decoder()` 和 `ANXINGJSON.encoder()`。時間欄位讀取 UTC ISO 8601，未知的列舉值保留在 `.unknown(String)`。

## 本機驗收

從專案根目錄執行下列命令。iOS 編譯需要本機已有的 iOS Simulator SDK。

```sh
cd ios/ANXINGKit
swift build && swift test
xcodebuild -scheme ANXINGKit -destination 'generic/platform=iOS Simulator' build
```

用戶端測試由 `URLProtocol` 回傳範例，涵蓋 Bearer、錯誤格式、刷新成功／失敗、併發刷新與建路重送。

## 重新擷取測試範例

在 `ios/ANXINGKit` 執行下列命令。指令用 Ruby 的 YAML 和 JSON 標準函式庫，將根目錄 `docs/api/anxing-openapi-v0.3.yaml` 的指定範例輸出到 `Tests/ANXINGKitTests/Fixtures/`。

```sh
ruby Scripts/extract-fixtures.rb
swift test
```

## 待完成

實際 Google 登入待取得 iOS OAuth 用戶端 ID 後驗證，真機 Keychain 尚未測試。App 設定方式見 `ios/ANXING/README.md`。
