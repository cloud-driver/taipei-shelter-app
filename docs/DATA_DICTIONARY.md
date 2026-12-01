# 安行資料字典

## 總覽

| 流程 | 資料與重跑步驟 |
|---|---|
| 原始 → 快照 | 官方名冊與 OSM 原始快照 → 名冊、步行路網與無障礙標記（`public_snapshot`）；民政局人口與里界 → 里別人口、圖形與 QA（`population_snapshot`）。離線沿用缺原始檔的版本庫快照，執行 `check_public_snapshot` 與 `check_population`。 |
| 原始 → 衍生 | OSM 公園候選（`match_osm_parks`）→ 人工審核座標。發布區人口與路網 → 起點（`origins`、`origins_all_nodes`）；捷運 OD 與起點 → 日間敏感度（`daytime`）；另建名冊外公園、門牌索引及捷運站點（`osm_parks`、`address_index`、`card_stations`）。 |
| 衍生 → 分析 | 起點、名冊、路網與敏感度輸入 → 全市可達性與供需（`access`、`supply`）、大安區策略實驗（`daan`、`daan_without_sa106_0038`）、圖表（`w1_maps`、`w2_maps`、`w3_maps`）及引用數字（`key_numbers`）。 |
| 快照 → App | `/api/v1` 以演練指定的快照版本提供場所與算路，在 SQLite 保存帳號、演練與路線；網頁避難卡另查門牌及地標。研究用人口與敏感度結果是報告輸出。 |

欄位路徑由 `$` 根物件開始，`*` 選取陣列的元素或物件的所有值。部分紀錄才有的鍵按所有紀錄的聯集列出；說明以「（選用）」開頭的欄位依條件出現，實檔可省略。地圖座標使用 WGS84，GeoJSON 順序是經度、緯度。CSV 的「型別」指讀取後的語意型別，空欄表示未提供。版本庫原始 OSM 標籤及以識別碼為鍵的索引另依其記錄層級說明。

## 全市公開資料與 OSM

來源、授權與導航條件詳見 [官方名冊與 OpenStreetMap](PUBLIC_DATA.md)。

### `data/public/accessibility.json`

- 用途：公開地圖輪椅及廁所評級。
- 產生程式：`scripts/build_public_snapshot.py`。
- 輸入：OSM Overpass 查詢結果，依來源標記 ODbL 1.0。
- 更新：取得同版原始資料後重新整備，執行 `check_public_snapshot` 核對快照。
- 限制：未查核完整路線。未知評級保留為 unknown。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `meta` | 物件 | — | 來源、品質、版本或建置中繼資料。 |
| `items` | 陣列 | — | 資料觀測陣列。 |

#### `$/meta`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `observations` | 整數 | 筆 | 正規化後的 OSM 無障礙觀測數。 |
| `matched_catalog_records` | 整數 | 筆 | 有 OSM 配對證據的名冊紀錄數。 |
| `ratings` | 物件 | 筆 | 各評級的觀測數。 |
| `catalog_ratings` | 物件 | 筆 | 避難名冊匹配後各評級的紀錄數，不含防空。 |
| `timestamp` | 文字 | UTC | 資料快照時間。 |
| `scope` | 文字 | — | 觀測快照涵蓋範圍。 |
| `source` | 文字 | — | 資料來源或其識別／描述。 |
| `license` | 文字 | — | 資料授權。 |
| `reference` | 文字 | — | 評級或來源的參考頁。 |
| `wheelmap_url` | 文字 | — | Wheelmap 網站網址。 |

#### `$/items/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `rating` | 文字 | — | 輪椅評級，yes、limited、no 或 unknown。 |
| `toilet_rating` | 文字 | — | 無障礙廁所評級，未知時為 unknown。 |
| `description` | 文字 | — | OSM 輪椅說明標籤的文字。 |
| `category` | 文字 | — | 由 OSM 設施、道路或休閒標籤取得的分類。 |
| `url` | 文字 | — | 來源網址或 OSM 物件網址。 |
| `timestamp` | 文字 | UTC | 資料快照時間。 |
| `check_date` | 文字／null | 日期文字 | OSM 查核日期或勘查日期標籤。 |
| `source` | 文字 | — | 資料來源或其識別／描述。 |
| `license` | 文字 | — | 資料授權。 |

### `data/public/addresses.json.gz`

- 用途：網頁避難卡門牌索引。
- 產生程式：`scripts/build_address_index.py`。
- 輸入：臺北市門牌 CSV、名冊與里界。
- 更新：以新月份原始 CSV 重跑 `address_index`，核對各行政區的落點樣本。
- 限制：忽略不符數字格式的門牌，使用原檔第一個同基礎門牌座標。位置為門牌點。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `meta` | 物件 | — | 來源、品質、版本或建置中繼資料。 |
| `streets` | 物件 | — | 按標準化街路段含巷弄、行政區及基礎門牌號碼的索引。 |

#### `$/meta`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `source` | 物件 | — | 資料來源或其識別／描述。 |
| `raw_file` | 文字 | — | 原始 CSV 檔名。 |
| `sha256` | 文字 | — | SHA-256 雜湊，為十六進位文字。 |
| `raw_rows` | 整數 | 筆 | 讀取的原始資料列數。 |
| `base_addresses` | 整數 | 筆 | 去除同一路段同區同號後的基礎門牌數。 |
| `conflicts` | 整數 | 筆 | 同一基礎門牌具有不同座標的個數。 |
| `skipped_number_rows` | 整數 | 筆 | 不符合一般數字門牌格式而略過的資料列。 |
| `district_mapping` | 物件 | — | 原始行政區代碼到區名的對照。 |
| `district_verification` | 物件 | — | 抽樣落點與推導行政區的核對摘要。 |
| `build_date` | 文字 | UTC 日期 | 建立門牌索引當日，重跑比對忽略此欄。 |

#### `$/meta/district_verification`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `method` | 文字 | — | 選擇、核對或分配所用方法。 |
| `sample_every` | 整數 | 筆 | 每幾筆原始資料抽查一次。 |
| `agreement` | 物件 | — | 按行政區代碼索引的抽查結果。 |

#### `$/meta/district_verification/agreement/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `sampled` | 整數 | 筆 | 該行政區抽查筆數。 |
| `matched` | 整數 | 筆 | 落點與推導行政區相符的筆數。 |
| `percent` | 數值 | % | 相符筆數占抽查筆數的百分比。 |

#### `$/streets/*/*/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `0` | 文字 | — | 門牌村里名，未提供時為空。 |
| `1` | 數值 | 度 | 門牌 WGS84 緯度。 |
| `2` | 數值 | 度 | 門牌 WGS84 經度。 |

### `data/public/catalog.json`

- 用途：公開名冊、避難卡與演練目的地來源。
- 產生程式：`scripts/build_public_snapshot.py`。
- 輸入：教育局收容名冊、防災公園、防空設施、消防署點位、OSM 與人工審核座標。
- 更新：取得同版原始資料後重新整備，執行 `check_public_snapshot` 核對快照。
- 限制：名冊容量為規劃值。未查核入口、開設與實際可通行狀態。

#### `$/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `kind` | 文字 | — | 名冊分類，收容、防災公園或防空。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `address` | 文字 | — | 來源門牌或位置描述。 |
| `lat` | 數值／null | 度 | WGS84 緯度。 |
| `lon` | 數值／null | 度 | WGS84 經度。 |
| `capacity` | 整數／null | 人 | 名冊列出的容納人數，未知留空。 |
| `earthquake` | 布林 | — | 名冊震災適用旗標。 |
| `earthquake_role` | 文字 | — | 震災適用、備用、不適用或防災公園分類。 |
| `status` | 文字 | — | unknown 為開設不明，closed 為名冊暫停用。 |
| `accessible_facility` | 布林／null | — | 官方名冊所列無障礙設施。 |
| `entrance_verified` | 布林 | — | 入口是否已查核，快照未經入口查核。 |
| `source` | 文字 | — | 依資料來源識別名冊紀錄。 |
| `coordinate_source` | 文字／null | — | 位置來源識別，含官方點位、OSM 匹配及人工補點。 |
| `coordinate_method` | 文字 | — | 位置取得或比對方式。 |
| `basement` | 文字 | — | 警察局防空設施的地下樓層文字。 |
| `location_quality` | 文字 | — | 由建置程式標記的定位品質。 |
| `wheelmap_osm` | 物件 | — | OSM 評級、證據及匹配資訊。 |
| `maximum_capacity` | 整數／null | 人 | 教育局名冊列出的最大容納人數。 |
| `notes` | 文字 | — | 來源備註或快照使用限制。 |
| `suspended` | 布林 | — | 名冊名稱或備註含暫停用。 |
| `indoor` | 布林 | — | 來源標示的室內用途，未提供留空。 |
| `outdoor` | 布林 | — | 來源標示的室外用途，未提供留空。 |
| `facility_type` | 文字 | — | 教育局名冊的場所類型。 |
| `service_area` | 文字 | — | 教育局名冊的服務里別文字。 |
| `floor_area_m2` | 數值／null | m² | 收容所面積。 |

#### `$/*/wheelmap_osm`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `rating` | 文字 | — | 輪椅評級，yes、limited、no 或 unknown。 |
| `toilet_rating` | 文字 | — | 無障礙廁所評級，未知時為 unknown。 |
| `conflicting` | 布林 | — | 匹配證據的已知評級是否互相衝突。 |
| `evidence` | 陣列 | — | 與名冊紀錄匹配的 OSM 觀測。 |
| `match_method` | 文字 | — | 匹配方式與限制。 |
| `route_verified` | 布林 | — | 是否查核路線，OSM 評級不提供全程查核。 |

### `data/public/osm-overpass.json.gz`

- 用途：道路與地標整備的 OSM 原始快照。
- 產生程式：`scripts/sync_public_data.py`。
- 輸入：OSM Overpass 查詢結果，依來源標記 ODbL 1.0。
- 更新：另行取得同範圍查詢結果並核對時間、授權及完整性。
- 限制：快照包含市界外緩衝區及不同型別物件。`tags` 鍵由來源提供。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `version` | 數值 | — | 快照版本或來源原始格式版本。 |
| `generator` | 文字 | — | 產出 Overpass 回應的服務版本。 |
| `osm3s` | 物件 | — | Overpass 快照時間和授權區塊。 |
| `elements` | 陣列 | — | Overpass 的節點、way 或 relation 陣列。 |

#### `$/osm3s`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `timestamp_osm_base` | 文字 | UTC | Overpass 區塊的 OSM 基準時間。 |
| `copyright` | 文字 | — | Overpass 回應的授權或歸屬文字。 |

#### `$/elements/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `type` | 文字 | — | GeoJSON 或 OSM 的記錄類型。 |
| `id` | 整數 | — | 此記錄的識別碼。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `tags` | 物件 | — | 來源 OSM 開放標籤。字典不列舉動態鍵。 |
| `nodes` | 陣列 | 節點 | 路網節點陣列或分析路網節點數。 |
| `members` | 陣列 | — | OSM relation 成員。 |

#### `$/elements/*/members/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `type` | 文字 | — | GeoJSON 或 OSM 的記錄類型。 |
| `ref` | 整數 | — | relation 成員參照的 OSM ID。 |
| `role` | 文字 | — | OSM relation 的成員角色。 |

### `data/public/osm-park-destinations.json`

- 用途：立即避險的名冊外公園敏感度輸入。
- 產生程式：`scripts/build_osm_parks.py`。
- 輸入：具名與未命名 OSM 公園、里界、名冊及人工審核座標。
- 更新：用同版原始資料執行 `osm_parks`。
- 限制：代表點位於公園面內。只供計算步行可達性，未取得容量及入口查核。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `description` | 文字 | — | 資料、情境或來源標籤的說明。 |
| `license` | 文字 | — | 資料授權。 |
| `rules` | 物件 | — | 場地或輸入篩選規則。 |
| `inputs` | 物件 | — | 輸入檔與來源紀錄。 |
| `counts` | 物件 | — | 依情境或來源條件彙整的計數。 |
| `excluded` | 物件 | — | 不納入的名冊 ID 或篩選排除統計，依資料層級。 |
| `registry_duplicates` | 陣列 | — | 公園與名冊目的地重複的證據陣列。 |
| `named` | 陣列 | — | 具名 OSM 公園或其標記。 |
| `unnamed` | 陣列 | — | 未命名 OSM 公園陣列。 |

#### `$/rules`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `osm_tag` | 文字 | — | 候選使用的 OSM 標籤及物件型別。 |
| `min_area_m2` | 整數 | m² | OSM 公園最低面積門檻。 |
| `excluded_name_words` | 陣列 | — | 排除公園名稱中的字串。 |
| `excluded_access` | 陣列 | — | 不接受的 OSM access 標記。 |
| `within` | 文字 | — | 點位落於臺北市的條件。 |
| `registry_duplicate` | 文字 | — | 與名冊目的地判定為重複的規則。 |
| `parts_dropped` | 文字 | — | 排除其他公園內部的公園點之規則。 |
| `decided` | 文字 | 日期 | 篩選規則決定日。 |

#### `$/inputs/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `file` | 文字 | — | 輸入來源資料路徑或檔名。 |
| `sha256` | 文字 | — | SHA-256 雜湊，為十六進位文字。 |
| `osm_timestamp` | 文字 | UTC | OSM 快照時間。 |

#### `$/counts`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `named` | 整數 | 處 | 採用具名 OSM 公園數。 |
| `unnamed` | 整數 | 處 | 採用未命名 OSM 公園數。 |
| `named_area_m2` | 整數 | m² | 採用具名公園面積合計。 |
| `unnamed_area_m2` | 整數 | m² | 採用未命名公園面積合計。 |

#### `$/registry_duplicates/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `osm` | 文字 | — | OSM 來源或形如 type/id 的物件識別。 |
| `name` | 文字／null | — | 供顯示的名稱。 |
| `registry_id` | 文字 | — | 與 OSM 物件判定重複的名冊 ID。 |
| `rule` | 文字 | — | 抽樣、篩選或匹配規則。 |

#### `$/named/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `osm` | 文字 | — | OSM 來源或形如 type/id 的物件識別。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `named` | 布林 | — | 具名 OSM 公園或其標記。 |
| `area_m2` | 整數 | m² | OSM 公園外框依投影計算的面積。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `point_method` | 文字 | — | 代表點選取方式。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |

#### `$/unnamed/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `osm` | 文字 | — | OSM 來源或形如 type/id 的物件識別。 |
| `name` | null | — | 供顯示的名稱。 |
| `named` | 布林 | — | 具名 OSM 公園或其標記。 |
| `area_m2` | 整數 | m² | OSM 公園外框依投影計算的面積。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `point_method` | 文字 | — | 代表點選取方式。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |

### `data/public/osm-places.json.gz`

- 用途：名冊座標輔助匹配與網頁避難卡地標。
- 產生程式：`scripts/build_public_snapshot.py`。
- 輸入：OSM Overpass 查詢結果，依來源標記 ODbL 1.0。
- 更新：取得同版原始資料後重新整備，執行 `check_public_snapshot` 核對快照。
- 限制：中心點或來源點位，未查核實際入口。`tags` 是原始 OSM 標籤。

#### `$/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `name` | 文字 | — | 供顯示的名稱。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `osm_type` | 文字 | — | OSM 物件類型。 |
| `osm_id` | 整數 | — | OSM 物件數字 ID。 |
| `tags` | 物件 | — | 來源 OSM 開放標籤。字典不列舉動態鍵。 |

### `data/public/osm-stations.json`

- 用途：網頁避難卡捷運與輕軌地標。
- 產生程式：`scripts/build_card_stations.py`。
- 輸入：W2 OSM 站點快照及所用 Overpass 查詢。
- 更新：以站點快照與查詢檔重跑 `card_stations`。
- 限制：保留站點來源物件，使用時再按臺北里界篩選與去重。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `meta` | 物件 | — | 來源、品質、版本或建置中繼資料。 |
| `stations` | 陣列 | — | 車站記錄陣列或站點資料來源。 |

#### `$/meta`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `title` | 文字 | — | 資料來源歸屬標題或事件標題。 |
| `license` | 文字 | — | 資料授權。 |
| `page` | 文字 | — | 資料集、授權或說明頁。 |
| `source_file` | 文字 | — | 建置使用的檔名或引用數字的來源檔路徑。 |
| `source_query` | 文字 | — | 建置站點時採用的查詢檔名。 |
| `osm_timestamp` | 文字 | UTC | OSM 快照時間。 |
| `element_count` | 整數 | 個 | 原始 OSM 物件個數。 |

#### `$/stations/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `osm_type` | 文字 | — | OSM 物件類型。 |
| `osm_id` | 整數 | — | OSM 物件數字 ID。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `station` | 文字 | — | subway 為捷運，light_rail 為輕軌。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |

### `data/public/population/daytime-mrt-2026-10.json`

- 用途：W2 捷運淨流入敏感度。
- 產生程式：`scripts/build_daytime.py`。
- 輸入：捷運分時 OD、OSM 車站、里界、戶籍人口與居住起點。
- 更新：用同月 OD 及匹配的站點和起點執行 `daytime`。
- 限制：只反映捷運與設定時段。總人口與逐里取整方式會造成不同的合計。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `label` | 文字 | — | 結果的顯示名稱。 |
| `source` | 物件 | — | 資料來源或其識別／描述。 |
| `rule` | 物件 | — | 抽樣、篩選或匹配規則。 |
| `weekdays_used` | 陣列 | 日期 | 納入計算的平日清單。 |
| `weekdays_dropped` | 陣列 | 日期 | 低於運量門檻而剔除的日期。 |
| `stations_total` | 整數 | 站 | OD 納入的全部車站數。 |
| `stations_in_taipei` | 整數 | 站 | 座標落在臺北市里界內的站數。 |
| `taipei_stations_net_presence` | 整數 | 人 | 里界內車站淨流入的加總。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `variants` | 物件 | — | 依半徑索引的站點分配結果。 |
| `stations` | 陣列 | — | 車站記錄陣列或站點資料來源。 |
| `villages` | 陣列 | 里 | 各里列數，或按里別的資料陣列。 |

#### `$/source`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `dataset` | 文字 | — | 原始資料集名稱與機關。 |
| `license` | 文字 | — | 資料授權。 |
| `file` | 文字 | — | 輸入來源資料路徑或檔名。 |
| `sha256` | 文字 | — | SHA-256 雜湊，為十六進位文字。 |
| `stations` | 文字 | — | 車站記錄陣列或站點資料來源。 |
| `origins` | 文字 | — | 分析使用的居住起點檔名。 |

#### `$/rule`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `cutoff_hour` | 整數 | 時 | 累計捷運出入量的截點小時。 |
| `weekday_floor_of_median` | 數值 | 比例 | 平日最低納入運量相對於平日中位數的比值。 |
| `weekday_median_ridership` | 數值 | 人次 | 平日運量中位數。 |
| `radii_m` | 陣列 | m | 測試的車站涵蓋半徑。 |
| `base_radius_m` | 整數 | m | 基準涵蓋半徑。 |
| `grid_step_m` | 整數 | m | 近似圓形涵蓋面積的取樣網格間距。 |
| `inflow_split` | 文字 | — | 淨流入分配至鄰近里的權重規則。 |
| `outflow_split` | 文字 | — | 淨流出分配至鄰近里的權重規則。 |
| `taipei_share` | 文字 | — | 以涵蓋面積估計可分配至臺北的比例之規則。 |

#### `$/variants/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `radius_m` | 整數 | m | 車站涵蓋半徑。 |
| `allocated_to_taipei` | 整數 | 人 | 分配至臺北各里的淨流入，合計後取整。 |
| `daytime_sensitivity_population` | 整數 | 人 | 逐里敏感度人口取整後加總。 |
| `villages_floored_at_zero` | 陣列 | — | 套用零值下限的里代碼清單。 |
| `villages_changed` | 整數 | 里 | 相較於戶籍人口有變動的里數。 |

#### `$/stations/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `station` | 文字 | — | OD 使用並對到 OSM 座標的站名。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `in_taipei` | 布林 | — | 車站位置是否落在臺北市里界。 |
| `district` | 文字／null | — | 臺北市行政區名。 |
| `village` | 文字／null | — | 里名。名冊可記多個服務里。 |
| `mean_net_presence` | 數值 | 人 | 符合條件平日在截點前平均出站減進站人數。 |
| `taipei_area_fraction` | 物件 | 比例 | 依半徑索引的圓形涵蓋區中臺北市面積比。 |
| `outflow_split_by_area` | 物件 | — | 依半徑索引，標示淨流出是否退回面積分配。 |

#### `$/villages/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `boundary_code` | 文字 | — | 里界圖 CPTVID，以文字保存。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `metro_net_presence_500` | 整數 | 人 | 500 m 分配半徑的淨流入量，逐里取整。 |
| `daytime_sensitivity_population_500` | 整數 | 人 | 500 m 分配半徑的戶籍人口加淨流入量，逐里取整。 |
| `metro_net_presence_800` | 整數 | 人 | 800 m 分配半徑的淨流入量，逐里取整。 |
| `daytime_sensitivity_population_800` | 整數 | 人 | 800 m 分配半徑的戶籍人口加淨流入量，逐里取整。 |

### `data/public/population/origins-2026-10.json`

- 用途：一級發布區人口加權的居住起點。
- 產生程式：`scripts/build_origins.py`。
- 輸入：里人口、里界、步行路網、住宅區 OSM 與一級發布區圖、年齡人口 XML。
- 更新：執行 `origins`。
- 限制：發布區資料與里人口期別不同。每個發布區以一個節點代表，部分節點合併，保留各里戶籍總數。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `max_origins_per_village` | 整數 | 點 | 舊抽樣／全節點對照法的每里上限。 |
| `walking_graph_timestamp` | 文字 | UTC | 輸入步行路網的 OSM 快照時間。 |
| `residential_osm_timestamp` | 文字 | UTC | OSM 住宅區資料快照時間。 |
| `residential_source_sha256` | 文字 | — | 原始住宅區 OSM 檔案 SHA-256。 |
| `residential_polygons` | 整數 | 個 | 由原始 OSM 物件解析的住宅區外框數。 |
| `residential_used` | 布林 | — | 是否採用住宅區外框選擇起點。 |
| `statistical_areas` | 物件 | — | 發布區人口、圖形來源及串接摘要。 |
| `license` | 文字 | — | 資料授權。 |
| `assumption` | 文字 | — | 居住起點的權重分配假設。 |
| `methods` | 物件 | 里 | 各起點選擇方法所用的里數。 |
| `villages` | 整數 | 里 | 各里列數，或按里別的資料陣列。 |
| `origins` | 整數 | 點 | 起點數、起點陣列或來源檔名，依記錄層級。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `entries` | 陣列 | — | 逐里的起點記錄。 |

#### `$/statistical_areas`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `source` | 文字 | — | 資料來源或其識別／描述。 |
| `license` | 文字 | — | 資料授權。 |
| `population_period` | 文字 | 年月 | 發布區人口資料期別。 |
| `boundary_file` | 文字 | — | 發布區圖檔名。 |
| `boundary_sha256` | 文字 | — | 發布區 SHP 檔 SHA-256。 |
| `population_sha256` | 文字 | — | 發布區人口 XML 檔 SHA-256。 |
| `population_total` | 整數 | 人 | 發布區人口來源總數。 |
| `join` | 物件 | — | 發布區人口、界線與節點的串接統計。 |

#### `$/statistical_areas/join`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `areas` | 整數 | 區 | 輸入的一級發布區數。 |
| `areas_without_people` | 整數 | 區 | 無人口的一級發布區數。 |
| `areas_outside_villages` | 陣列 | — | 代表點在里界外的發布區代碼。 |
| `node_inside_area` | 整數 | 區 | 使用區內節點的發布區數。 |
| `node_nearby` | 整數 | 區 | 使用鄰近節點的發布區數。 |
| `areas_without_node` | 陣列 | — | 沒有找到可用節點的發布區。 |
| `population_in_used_areas` | 整數 | 人 | 已納入起點分配的發布區原始人口。 |
| `fallback_villages` | 陣列 | — | 缺少可用發布區時採替代規則的里。 |

#### `$/entries/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `boundary_code` | 文字 | — | 里界圖 CPTVID，以文字保存。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `method` | 文字 | — | 選擇、核對或分配所用方法。 |
| `candidate_nodes` | 整數 | 節點 | 該里用於選取起點的候選節點數。 |
| `origins` | 陣列 | 點 | 起點數、起點陣列或來源檔名，依記錄層級。 |

#### `$/entries/*/origins/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `node` | 文字 | — | 起點對應的路網節點 ID。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `population` | 整數 | 人 | 記錄所代表的戶籍或起點人口。 |
| `areas` | 陣列 | 區 | 輸入的一級發布區數。 |

### `data/public/population/origins-all-nodes-2026-10.json`

- 用途：均分到所選里內步行節點的對照起點。
- 產生程式：`scripts/build_origins.py`。
- 輸入：里人口、里界、步行路網；住宅區快照用於記錄輸入來源。
- 更新：執行 `origins_all_nodes`（`--ignore-residential`）。
- 限制：路網節點作需求點，里內均分為敏感度假設。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `max_origins_per_village` | 整數 | 點 | 舊抽樣／全節點對照法的每里上限。 |
| `walking_graph_timestamp` | 文字 | UTC | 輸入步行路網的 OSM 快照時間。 |
| `residential_osm_timestamp` | 文字 | UTC | OSM 住宅區資料快照時間。 |
| `residential_source_sha256` | 文字 | — | 原始住宅區 OSM 檔案 SHA-256。 |
| `residential_polygons` | 整數 | 個 | 由原始 OSM 物件解析的住宅區外框數。 |
| `residential_used` | 布林 | — | 是否採用住宅區外框選擇起點。 |
| `license` | 文字 | — | 資料授權。 |
| `assumption` | 文字 | — | 居住起點的權重分配假設。 |
| `methods` | 物件 | 里 | 各起點選擇方法所用的里數。 |
| `villages` | 整數 | 里 | 各里列數，或按里別的資料陣列。 |
| `origins` | 整數 | 點 | 起點數、起點陣列或來源檔名，依記錄層級。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `entries` | 陣列 | — | 逐里的起點記錄。 |

#### `$/entries/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `boundary_code` | 文字 | — | 里界圖 CPTVID，以文字保存。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `method` | 文字 | — | 選擇、核對或分配所用方法。 |
| `candidate_nodes` | 整數 | 節點 | 該里用於選取起點的候選節點數。 |
| `origins` | 陣列 | 點 | 起點數、起點陣列或來源檔名，依記錄層級。 |

#### `$/entries/*/origins/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `node` | 文字 | — | 起點對應的路網節點 ID。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `population` | 整數 | 人 | 記錄所代表的戶籍或起點人口。 |

### `data/public/population/qa-2026-10.json`

- 用途：里人口對官方全市與區總數的核對。
- 產生程式：`data/public/population/pipeline/audit.py`。
- 輸入：民政局各里分齡人口、各區總數與里界圖，見 `data/public/population/pipeline/README.md`。
- 更新：使用同一期完整來源包，依 `rerun.sh` 與 `audit.py` 說明重做整備，再跑 `check_population`。
- 限制：戶籍人口是月快照。代碼轉換只查核本期，勿推定在場人口或避難需求。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `joined_rows` | 整數 | 里 | 成功和里界串接的里別列數。 |
| `district_checks` | 陣列 | — | 各區及全市的人口與里數核對列。 |
| `name_discrepancies` | 陣列 | — | 人口來源與里界原始名稱不一致的紀錄。 |
| `geometry_crs` | 文字 | — | 計算面積及有效性所用的座標參考系統。 |
| `valid_geometries` | 整數 | 里 | 依資料整備檢查屬有效的里界數。 |

#### `$/district_checks/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `district` | 文字 | — | 臺北市行政區名。 |
| `joined_population` | 整數 | 人 | 人口與里界串接後加總的人口。 |
| `official_population` | 整數 | 人 | 官方區／市人口總數。 |
| `population_difference` | 整數 | 人 | 串接人口減官方人口。 |
| `joined_villages` | 整數 | 里 | 成功串接的里數。 |
| `official_villages` | 整數 | 里 | 官方區／市里數。 |

### `data/public/population/villages-2026-10.csv`

- 用途：各里戶籍人口與幾何面積。
- 產生程式：`data/public/population/pipeline/audit.py`。
- 輸入：民政局各里分齡人口、各區總數與里界圖，見 `data/public/population/pipeline/README.md`。
- 更新：使用同一期完整來源包，依 `rerun.sh` 與 `audit.py` 說明重做整備，再跑 `check_population`。
- 限制：戶籍人口是月快照。代碼轉換只查核本期，勿推定在場人口或避難需求。

#### `CSV`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `population_code` | 文字 | — | 民政局人口資料的里代碼，以文字保存。 |
| `boundary_code` | 文字 | — | 里界圖 CPTVID，以文字保存。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `population_source_name` | 文字 | — | 人口資料原始里名。 |
| `boundary_source_name` | 文字 | — | 里界來源原始里名。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `population_65_plus` | 整數 | 人 | 65 歲以上戶籍人口。 |
| `share_65_plus` | 數值 | 比例 | 65 歲以上戶籍人口除以戶籍總人口。 |
| `area_km2` | 數值 | km² | 由 TWD97 TM2 圖形計算的面積。 |
| `people_per_km2` | 數值 | 人／km² | 戶籍人口除以里面積。 |

### `data/public/population/villages-2026-10.geojson`

- 用途：WGS84 里界及屬性，供製圖與落點。
- 產生程式：`data/public/population/pipeline/audit.py`。
- 輸入：民政局各里分齡人口、各區總數與里界圖，見 `data/public/population/pipeline/README.md`。
- 更新：使用同一期完整來源包，依 `rerun.sh` 與 `audit.py` 說明重做整備，再跑 `check_population`。
- 限制：戶籍人口是月快照。代碼轉換只查核本期，勿推定在場人口或避難需求。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `type` | 文字 | — | GeoJSON 或 OSM 的記錄類型。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `features` | 陣列 | — | GeoJSON 里界要素陣列。 |

#### `$/features/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `type` | 文字 | — | GeoJSON 或 OSM 的記錄類型。 |
| `properties` | 物件 | — | 里要素的代碼、名稱及人口屬性。 |
| `geometry` | 物件 | 度 | WGS84 幾何，座標陣列以經度在前。 |

#### `$/features/*/properties`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `population_code` | 文字 | — | 民政局人口資料的里代碼，以文字保存。 |
| `boundary_code` | 文字 | — | 里界圖 CPTVID，以文字保存。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `population_source_name` | 文字 | — | 人口資料原始里名。 |
| `boundary_source_name` | 文字 | — | 里界來源原始里名。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `population_65_plus` | 整數 | 人 | 65 歲以上戶籍人口。 |
| `share_65_plus` | 數值 | 比例 | 65 歲以上戶籍人口除以戶籍總人口。 |
| `area_km2` | 數值 | km² | 由 TWD97 TM2 圖形計算的面積。 |
| `people_per_km2` | 數值 | 人／km² | 戶籍人口除以里面積。 |

#### `$/features/*/geometry`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `type` | 文字 | — | GeoJSON 或 OSM 的記錄類型。 |
| `coordinates` | 陣列 | 度 | GeoJSON 幾何的座標陣列。 |
| `geometries` | 陣列 | — | GeometryCollection 包含的子幾何。 |

### `data/public/reviewed-coordinates.json`

- 用途：W2 人工審核座標的採用依據。
- 產生程式：人工審核，見 `docs/W2-park-review.md`。
- 輸入：W2 候選、原始 OSM 幾何與名冊位置文字。
- 更新：逐筆核對並保存採用或退回原因，重建名冊時只補無官方座標的紀錄。
- 限制：代表點為公園面內位置，未查核入口。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `description` | 文字 | — | 資料、情境或來源標籤的說明。 |
| `license` | 文字 | — | 資料授權。 |
| `candidates` | 文字 | — | 候選資料來源，或某筆名冊位置的 OSM 候選陣列。 |
| `reviewed_by` | 文字 | — | 人工審核責任來源。 |
| `sites` | 陣列 | 處 | 場所筆數、場所列表或情境摘要，依資料層級。 |
| `summary` | 物件 | — | 計數或按策略彙整的種子統計。 |

#### `$/sites/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `decision` | 文字 | — | 人工採用或不採用的結論。 |
| `osm` | 文字／null | — | OSM 來源或形如 type/id 的物件識別。 |
| `osm_name` | 文字／null | — | OSM 來源名稱。 |
| `name_match` | 文字 | — | 名稱比對級別或名冊位置描述配對。 |
| `lat` | 數值／null | 度 | WGS84 緯度。 |
| `lon` | 數值／null | 度 | WGS84 經度。 |
| `point_method` | 文字 | — | 代表點選取方式。 |
| `area_m2` | 整數 | m² | OSM 公園外框依投影計算的面積。 |
| `point_in` | 文字 | — | 代表點落在的行政區及里。 |
| `osm_timestamp` | 文字 | UTC | OSM 快照時間。 |
| `reviewed_at` | 文字 | 日期 | 人工審核日期。 |
| `note` | 文字 | — | 查核補充或數值推導方式。 |

#### `$/summary`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `adopted` | 整數 | 筆 | 採用的人工審核紀錄數。 |
| `not_adopted` | 整數 | 筆 | 不採用的人工審核紀錄數。 |

### `data/public/shelters.csv`

- 用途：公開名冊完整匯出。
- 產生程式：`scripts/build_public_snapshot.py`。
- 輸入：教育局收容名冊、防災公園、防空設施、消防署點位、OSM 與人工審核座標。
- 更新：取得同版原始資料後重新整備，執行 `check_public_snapshot` 核對快照。
- 限制：名冊容量為規劃值。未查核入口、開設與實際可通行狀態。

#### `CSV`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `kind` | 文字 | — | 名冊分類，收容、防災公園或防空。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `address` | 文字 | — | 來源門牌或位置描述。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `capacity` | 整數 | 人 | 名冊列出的容納人數，未知留空。 |
| `earthquake` | 布林 | — | 名冊震災適用旗標。 |
| `earthquake_role` | 文字 | — | 震災適用、備用、不適用或防災公園分類。 |
| `indoor` | 布林 | — | 來源標示的室內用途，未提供留空。 |
| `outdoor` | 布林 | — | 來源標示的室外用途，未提供留空。 |
| `facility_type` | 文字 | — | 教育局名冊的場所類型。 |
| `status` | 文字 | — | 記錄狀態，值依此節的來源定義。 |
| `source` | 文字 | — | 資料來源或其識別／描述。 |
| `coordinate_source` | 文字 | — | 位置來源識別，含官方點位、OSM 匹配及人工補點。 |
| `coordinate_method` | 文字 | — | 位置取得或比對方式。 |
| `entrance_verified` | 布林 | — | 入口是否已查核，快照未經入口查核。 |

### `data/public/sources.json`

- 用途：公開快照版本、來源、筆數及品質摘要。
- 產生程式：`scripts/build_public_snapshot.py`，後續補錄審核、門牌來源。
- 輸入：公開資料建置統計、來源檔雜湊與授權、門牌索引中繼資料。
- 更新：取得同版原始資料後重新整備，執行 `check_public_snapshot` 核對快照。
- 限制：名冊容量為規劃值。未查核入口、開設與實際可通行狀態。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `snapshot_at` | 文字 | UTC | 快照建置時間。 |
| `version` | 文字 | — | 快照版本或來源原始格式版本。 |
| `sources` | 物件 | — | 按來源識別碼索引的來源與版本資訊。 |
| `raw_counts` | 物件 | 筆 | 依來源或分類記載的原始快照筆數。 |
| `catalog_count` | 整數 | 筆 | 名冊總紀錄數。 |
| `kind_counts` | 物件 | 筆 | 按名冊類別加總的紀錄數。 |
| `earthquake_records` | 整數 | 筆 | 適用震災、備用及防災公園紀錄數。 |
| `located_earthquake_records` | 整數 | 筆 | 其中有座標的震災相關紀錄數。 |
| `closed_earthquake_records` | 整數 | 筆 | 其中已停用的震災相關紀錄數。 |
| `unlocated_count` | 整數 | 筆 | 所有名冊類別的無座標紀錄數。 |
| `coordinate_sources` | 物件 | 筆 | 依定位來源或未定位分類的名冊紀錄數。 |
| `osm` | 物件 | — | 步行路網來源、時間、授權與數量。 |
| `accessibility` | 物件 | — | OSM 無障礙觀測、匹配與來源摘要。 |
| `issues` | 陣列 | — | 公開資料整備時發現的問題。 |
| `notes` | 陣列 | — | 來源備註或快照使用限制。 |

#### `$/sources/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `title` | 文字 | — | 資料來源歸屬標題或事件標題。 |
| `agency` | 文字 | — | 發行機關。 |
| `page` | 文字 | — | 資料集、授權或說明頁。 |
| `url` | 文字 | — | 來源網址或 OSM 物件網址。 |
| `published_version` | 文字 | — | 來源公告的版本說明。 |
| `license` | 文字 | — | 資料授權。 |
| `sha256` | 文字 | — | SHA-256 雜湊，為十六進位文字。 |
| `bytes` | 整數 | 位元組 | 來源快照檔案大小。 |
| `downloaded_at` | 文字 | UTC | 來源檔修改時間，作下載時間的紀錄。 |

#### `$/osm`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `timestamp` | 文字 | UTC | 資料快照時間。 |
| `license` | 文字 | — | 資料授權。 |
| `attribution` | 文字 | — | 資料來源歸屬。 |
| `bounds` | 陣列 | 度 | 來源查詢範圍或路網指定的邊界。 |
| `source` | 文字 | — | 資料來源或其識別／描述。 |
| `status` | 文字 | — | 記錄狀態，值依此節的來源定義。 |
| `node_count` | 整數 | 節點 | 步行路網節點數。 |
| `edge_count` | 整數 | 路段 | 步行路網路段數。 |

#### `$/accessibility`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `observations` | 整數 | 筆 | 正規化後的 OSM 無障礙觀測數。 |
| `matched_catalog_records` | 整數 | 筆 | 有 OSM 配對證據的名冊紀錄數。 |
| `ratings` | 物件 | 筆 | 各評級的觀測數。 |
| `catalog_ratings` | 物件 | 筆 | 避難名冊匹配後各評級的紀錄數，不含防空。 |
| `timestamp` | 文字 | UTC | 資料快照時間。 |
| `scope` | 文字 | — | 觀測快照涵蓋範圍。 |
| `source` | 文字 | — | 資料來源或其識別／描述。 |
| `license` | 文字 | — | 資料授權。 |
| `reference` | 文字 | — | 評級或來源的參考頁。 |
| `wheelmap_url` | 文字 | — | Wheelmap 網站網址。 |

#### `$/issues/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `source` | 文字 | — | 資料來源或其識別／描述。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `reason` | 文字 | — | 略過原因或管理員操作理由。 |
| `id` | 文字 | — | 此記錄的識別碼。 |

### `data/public/unlocated.json`

- 用途：保留無可靠座標的名冊紀錄。
- 產生程式：`scripts/build_public_snapshot.py`。
- 輸入：教育局收容名冊、防災公園、防空設施、消防署點位、OSM 與人工審核座標。
- 更新：取得同版原始資料後重新整備，執行 `check_public_snapshot` 核對快照。
- 限制：用來追蹤待定位紀錄。沒有可靠座標時不出圖、不導航。

#### `$/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `kind` | 文字 | — | 名冊分類，收容、防災公園或防空。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `address` | 文字 | — | 來源門牌或位置描述。 |
| `lat` | null | 度 | WGS84 緯度。 |
| `lon` | null | 度 | WGS84 經度。 |
| `capacity` | 整數／null | 人 | 名冊列出的容納人數，未知留空。 |
| `maximum_capacity` | 整數／null | 人 | 教育局名冊列出的最大容納人數。 |
| `earthquake` | 布林 | — | 名冊震災適用旗標。 |
| `earthquake_role` | 文字 | — | 震災適用、備用、不適用或防災公園分類。 |
| `status` | 文字 | — | 記錄狀態，值依此節的來源定義。 |
| `notes` | 文字 | — | 來源備註或快照使用限制。 |
| `suspended` | 布林 | — | 名冊名稱或備註含暫停用。 |
| `indoor` | 布林 | — | 來源標示的室內用途，未提供留空。 |
| `outdoor` | 布林 | — | 來源標示的室外用途，未提供留空。 |
| `facility_type` | 文字 | — | 教育局名冊的場所類型。 |
| `service_area` | 文字 | — | 教育局名冊的服務里別文字。 |
| `floor_area_m2` | 數值／null | m² | 收容所面積。 |
| `accessible_facility` | 布林 | — | 官方名冊所列無障礙設施。 |
| `entrance_verified` | 布林 | — | 入口是否已查核，快照未經入口查核。 |
| `source` | 文字 | — | 資料來源或其識別／描述。 |
| `coordinate_source` | null | — | 位置來源識別，含官方點位、OSM 匹配及人工補點。 |
| `coordinate_method` | 文字 | — | 位置取得或比對方式。 |
| `location_quality` | 文字 | — | 由建置程式標記的定位品質。 |
| `wheelmap_osm` | 物件 | — | OSM 評級、證據及匹配資訊。 |

#### `$/*/wheelmap_osm`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `rating` | 文字 | — | 輪椅評級，yes、limited、no 或 unknown。 |
| `toilet_rating` | 文字 | — | 無障礙廁所評級，未知時為 unknown。 |
| `conflicting` | 布林 | — | 匹配證據的已知評級是否互相衝突。 |
| `evidence` | 陣列 | — | 與名冊紀錄匹配的 OSM 觀測。 |
| `match_method` | 文字 | — | 匹配方式與限制。 |
| `route_verified` | 布林 | — | 是否查核路線，OSM 評級不提供全程查核。 |

### `data/public/walking-graph.json.gz`

- 用途：公開導航及分析使用的步行路網。
- 產生程式：`scripts/build_public_snapshot.py`、`app/osm_graph.py`。
- 輸入：`osm-overpass.json.gz`，保留步行方向與節點障礙。
- 更新：取得同版原始資料後重新整備，執行 `check_public_snapshot` 核對快照。
- 限制：快照未反映震後道路及查核過的入口。無障礙限制會排除未知路段。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `nodes` | 陣列 | 節點 | 路網節點陣列或分析路網節點數。 |
| `edges` | 陣列 | 路段 | 路網路段陣列或分析路網路段數。 |
| `timestamp` | 文字 | UTC | 資料快照時間。 |
| `license` | 文字 | — | 資料授權。 |
| `attribution` | 文字 | — | 資料來源歸屬。 |
| `bounds` | 陣列 | 度 | 來源查詢範圍或路網指定的邊界。 |
| `source` | 文字 | — | 資料來源或其識別／描述。 |

#### `$/nodes/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |

#### `$/edges/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `a` | 文字 | — | 路段起端節點 ID。 |
| `b` | 文字 | — | 路段末端節點 ID。 |
| `length` | 數值 | m | 沿折線逐段計算的步行路網長度。 |
| `way_id` | 整數 | — | 來源 OSM way 的 ID。 |
| `geometry` | 陣列 | 度 | WGS84 幾何，座標陣列以經度在前。 |
| `stairs` | 布林 | — | OSM 樓梯路段標記。 |
| `slope` | 數值／null | % | OSM 坡度標籤解析所得絕對值，未知為空。 |
| `width` | 數值／null | m | OSM 寬度或估計寬度，未知為空。 |
| `surface_ok` | 布林／null | — | 依路面標籤判定，無法判定時為空。 |
| `wheelchair` | 文字／null | — | OSM 原始輪椅通行標籤。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `highway` | 文字 | — | OSM 路型標籤。 |
| `tunnel` | 文字／null | — | OSM 隧道標籤。 |
| `foot_direction` | 文字 | — | OSM 步行單行方向，預設雙向。 |

## 分析輸出

資料用於對照假設及核對來源。兩版大安區實驗的欄位相同，資料條件分別列出。

### `docs/http-benchmark.json`

- 用途：早期原型 HTTP 讀取效能紀錄。
- 產生程式：未確認，見 `TEST_REPORT.md`。
- 輸入：當時的合成演練後端測試。
- 更新：需相同服務、請求集合與並行條件，原始測量程式未確認。
- 限制：依賴硬體、服務狀態與請求集合。W7 離線重跑範圍不含此量測。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `requests` | 整數 | 次 | 效能量測的 HTTP 請求數。 |
| `concurrency` | 整數 | 個 | 效能量測的並行請求數。 |
| `failures` | 整數 | 次 | 檢查或請求失敗次數。 |
| `p50_ms` | 數值 | ms | HTTP 請求時間中位數。 |
| `p95_ms` | 數值 | ms | HTTP 請求時間第 95 百分位數。 |
| `max_ms` | 數值 | ms | 最長 HTTP 請求時間。 |

### `docs/key-numbers.json`

- 用途：週報、README 及分析情境的引用數字。
- 產生程式：`scripts/extract_key_numbers.py`。
- 輸入：本字典所列的名冊、快照檢查、人口、可達性、供需、實驗與避難卡輸出。
- 更新：重跑 `key_numbers`，並執行 `tests/test_key_numbers.py` 核對文字引用。
- 限制：數字沿用各來源的限制，舊版本和缺佐證的歷史引用另記交接。

#### `$/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `key` | 文字 | — | 資料或機制定義的識別鍵。 |
| `value` | 整數／數值 | — | 數值本身，單位由 unit 提供。 |
| `unit` | 文字 | — | 引用數值的計量單位。 |
| `source_file` | 文字 | — | 建置使用的檔名或引用數字的來源檔路徑。 |
| `source_path` | 文字 | — | 來源檔的 JSON 指標或 CSV 列選擇條件。 |
| `note` | 文字 | — | 查核補充或數值推導方式。 |

### `docs/population-check.json`

- 用途：人口、幾何、名冊與情境核對。
- 產生程式：`scripts/check_population.py`。
- 輸入：里人口 CSV、里界、QA 與公開名冊。
- 更新：執行 `check_population`。
- 限制：官方對照總數取自同一資料包。各區容量比只供盤點。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `status` | 文字 | — | 記錄狀態，值依此節的來源定義。 |
| `failures` | 陣列 | — | 不符合查核條件時記下的訊息。 |
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `villages` | 整數 | 里 | 各里列數，或按里別的資料陣列。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `population_65_plus` | 整數 | 人 | 65 歲以上戶籍人口。 |
| `name_exceptions` | 陣列 | — | 從人口 QA 保留的里名例外紀錄。 |
| `geometry` | 物件 | — | 里圖幾何類型與重算面積的查核結果。 |
| `catalog_join` | 物件 | — | 名冊點位與里界串接、分組計數及差異。 |
| `scenarios` | 物件 | — | 立即避險、學校操場敏感度及室內收容摘要。 |
| `limits` | 陣列 | — | 分析或查核限制文字。 |

#### `$/geometry`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `max_relative_area_difference` | 數值 | 比例 | 以程式重算面積和來源面積的最大相對差。 |
| `non_polygon_features` | 陣列 | — | 包含被忽略非面幾何的里界紀錄。 |

#### `$/catalog_join`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `counts` | 物件 | — | 依情境或來源條件彙整的計數。 |
| `catalog_village_names_not_in_boundaries` | 陣列 | — | 名冊里名欄與里界名稱無法直接對應的紀錄。 |
| `located_outside_all_villages` | 陣列 | — | 未落入任一里界的名冊點位。 |
| `point_in_other_village` | 陣列 | — | 落點與名冊里名不一致的紀錄。 |

#### `$/scenarios/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `usable_sites` | 整數 | 處 | 按不同分析情境篩選的可用目的地數。 |
| `capacity_total` | 整數 | 人 | 可計入的名冊容量合計。 |
| `capacity_unknown` | 陣列 | — | 名冊容量未知的場所 ID。 |
| `excluded_by_reason` | 物件 | 筆 | 按原因索引的排除筆數。 |
| `excluded` | 陣列 | — | 不納入的名冊 ID 或篩選排除統計，依資料層級。 |
| `districts` | 物件 | — | 按行政區索引的統計。 |

#### `$/scenarios/*/districts/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `sites` | 整數 | 處 | 場所筆數、場所列表或情境摘要，依資料層級。 |
| `capacity` | 整數 | 人 | 名冊列出的容納人數，未知留空。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `villages` | 整數 | 里 | 各里列數，或按里別的資料陣列。 |
| `capacity_per_100_residents` | 數值 | 人／百人 | 名冊容量除以戶籍人口，再乘以 100。 |

### `docs/public-snapshot-check.json`

- 用途：公開快照一致性與各區路線抽樣。
- 產生程式：`scripts/check_public_snapshot.py`。
- 輸入：名冊、來源中繼資料、步行路網與無障礙標記。
- 更新：執行 `check_public_snapshot`。
- 限制：每區取一條路線。量測耗時隨主機和執行變動。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `status` | 文字 | — | 記錄狀態，值依此節的來源定義。 |
| `catalog_count` | 整數 | 筆 | 名冊總紀錄數。 |
| `kinds` | 物件 | 筆 | 依收容、防災公園、防空分類的名冊數。 |
| `unlocated` | 整數 | 筆 | 缺少可靠位置的名冊紀錄數。 |
| `accessibility` | 物件 | — | OSM 無障礙觀測、匹配與來源摘要。 |
| `osm_timestamp` | 文字 | UTC | OSM 快照時間。 |
| `graph_nodes` | 整數 | 節點 | 驗證的步行路網節點數。 |
| `graph_edges` | 整數 | 路段 | 驗證的步行路網路段數。 |
| `district_routes` | 陣列 | — | 每個行政區的路線查核。 |
| `elapsed_seconds` | 數值 | s | 檢查腳本實際耗時。重跑比較忽略此欄。 |

#### `$/accessibility`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `observations` | 整數 | 筆 | 正規化後的 OSM 無障礙觀測數。 |
| `matched_catalog_records` | 整數 | 筆 | 有 OSM 配對證據的名冊紀錄數。 |
| `ratings` | 物件 | 筆 | 各評級的觀測數。 |
| `catalog_ratings` | 物件 | 筆 | 避難名冊匹配後各評級的紀錄數，不含防空。 |
| `timestamp` | 文字 | UTC | 資料快照時間。 |
| `scope` | 文字 | — | 觀測快照涵蓋範圍。 |
| `source` | 文字 | — | 資料來源或其識別／描述。 |
| `license` | 文字 | — | 資料授權。 |
| `reference` | 文字 | — | 評級或來源的參考頁。 |
| `wheelmap_url` | 文字 | — | Wheelmap 網站網址。 |

#### `$/district_routes/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `district` | 文字 | — | 臺北市行政區名。 |
| `target` | 文字 | — | 查核路線的目標公園名。 |
| `distance_m` | 數值 | m | 查核路線的步行路網距離。 |
| `edges` | 整數 | 路段 | 抽樣路線走過的路段數。 |
| `coordinates` | 整數 | 點 | 抽樣路線幾何中的座標點數。 |

### `docs/reproduce-report.json`

- 用途：離線重跑證據與比對結果。
- 產生程式：`scripts/reproduce.py`。
- 輸入：各步驟的原始檔、版本庫參照及工作目錄產出。
- 更新：執行 `scripts/reproduce.py`，預設寫入工作目錄的 `docs/`。
- 限制：記錄略過的原始檔與差異，無耗時或主機資訊。同檔雜湊語意見 `sha256_content`。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `steps` | 陣列 | — | 依執行順序排列的重跑步驟。 |
| `committed_snapshot_inputs` | 陣列 | — | 版本庫快照與雜湊。 |
| `historical_files` | 陣列 | — | 不重跑的歷史紀錄檔、雜湊與原因。 |

#### `$/steps/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `name` | 文字 | — | 供顯示的名稱。 |
| `script` | 文字 | — | 步驟所執行的相對路徑。 |
| `inputs` | 陣列 | — | 輸入檔與來源紀錄。 |
| `raw_inputs` | 陣列 | — | 預期原始檔與雜湊，缺少時雜湊為空。 |
| `outputs` | 陣列 | — | 本次產出、雜湊及比對結果。 |
| `status` | 文字 | — | 記錄狀態，值依此節的來源定義。 |
| `reason` | 文字 | — | （選用）步驟略過時記錄略過原因。 |
| `missing_raw_inputs` | 陣列 | — | （選用）步驟略過時列出不存在的原始檔相對路徑。 |
| `committed_fallbacks` | 陣列 | — | （選用）步驟略過時沿用的版本庫輸出與雜湊。 |
| `missing_inputs` | 陣列 | — | （選用）步驟因缺少前置輸入而失敗時列出缺少的相對路徑。 |
| `exit_code` | 整數 | — | （選用）子程序非零結束時的結束代碼。 |
| `missing_outputs` | 陣列 | — | （選用）步驟未產出預期檔案時列出缺少的相對路徑。 |
| `error_type` | 文字 | — | （選用）執行步驟發生 `OSError` 或 `ValueError` 時的例外型別名稱。 |

#### `$/steps/*/inputs/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `path` | 文字 | — | 資料檔的版本庫相對路徑。 |
| `origin` | 文字 | — | 對應本次執行產物、版本庫快照或本機原始檔。 |
| `sha256` | 文字 | — | SHA-256 雜湊，為十六進位文字。 |
| `sha256_content` | 文字 | — | （選用）本次執行產物為 `.gz` 或含揮發欄位時，標記雜湊對象為解壓內容或移除揮發欄位的 JSON。 |

#### `$/steps/*/raw_inputs/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `path` | 文字 | — | 資料檔的版本庫相對路徑。 |
| `origin` | 文字 | — | 對應本次執行產物、版本庫快照或本機原始檔。 |
| `sha256` | 文字／null | — | SHA-256 雜湊，為十六進位文字。 |

#### `$/steps/*/outputs/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `path` | 文字 | — | 資料檔的版本庫相對路徑。 |
| `sha256` | 文字 | — | SHA-256 雜湊，為十六進位文字。 |
| `sha256_content` | 文字 | — | 雜湊對象為檔案、解壓內容或移除揮發欄位的 JSON。 |
| `comparison` | 文字 | — | 逐位元相同、內容等價或不同。 |
| `difference` | 物件 | — | （選用）比對結果為 `different` 時的短摘要，例如欄位或大小。 |
| `volatile_keys` | 陣列 | — | （選用）該輸出定義揮發欄位時，列出比對前排除的 JSON 鍵。 |

#### `$/steps/*/committed_fallbacks/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `path` | 文字 | — | 資料檔的版本庫相對路徑。 |
| `origin` | 文字 | — | 對應本次執行產物、版本庫快照或本機原始檔。 |
| `sha256` | 文字 | — | SHA-256 雜湊，為十六進位文字。 |

#### `$/committed_snapshot_inputs/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `path` | 文字 | — | 資料檔的版本庫相對路徑。 |
| `origin` | 文字 | — | 對應本次執行產物、版本庫快照或本機原始檔。 |
| `sha256` | 文字 | — | SHA-256 雜湊，為十六進位文字。 |

#### `$/historical_files/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `path` | 文字 | — | 資料檔的版本庫相對路徑。 |
| `origin` | 文字 | — | 對應本次執行產物、版本庫快照或本機原始檔。 |
| `sha256` | 文字 | — | SHA-256 雜湊，為十六進位文字。 |
| `reason` | 文字 | — | 不重跑的原因。 |

### `docs/w2-park-candidates.json`

- 用途：W2 審核紀錄，不重跑。保留補齊座標前 23 處未定位室外場所與 OSM 候選。
- 產生程式：`scripts/match_osm_parks.py`。
- 輸入：座標補齊前的名冊、里界與 W2 公園查詢。
- 更新：W2 審核紀錄，不重跑；現行未定位場所改看 `docs/w2-park-candidates-remaining.json`。
- 限制：現行名冊已納入 21 處人工審核座標，無法重現此檔內容；`reproduce.py` 以 `historical_files` 記錄其 SHA-256。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `osm_timestamp` | 文字 | UTC | OSM 快照時間。 |
| `osm_license` | 文字 | — | 候選 OSM 資料的授權。 |
| `note` | 文字 | — | 查核補充或數值推導方式。 |
| `sites` | 陣列 | 處 | 場所筆數、場所列表或情境摘要，依資料層級。 |
| `summary` | 物件 | — | 計數或按策略彙整的種子統計。 |

#### `$/sites/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `address` | 文字 | — | 來源門牌或位置描述。 |
| `capacity` | 整數 | 人 | 名冊列出的容納人數，未知留空。 |
| `review` | 文字 | — | 候選報告的人工審核狀態。 |
| `candidates` | 陣列 | — | 候選資料來源，或某筆名冊位置的 OSM 候選陣列。 |

#### `$/sites/*/candidates/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `osm` | 文字 | — | OSM 來源或形如 type/id 的物件識別。 |
| `osm_url` | 文字 | — | OSM 候選物件的網址。 |
| `osm_name` | 文字 | — | OSM 來源名稱。 |
| `name_match` | 文字 | — | 名稱比對級別或名冊位置描述配對。 |
| `tags` | 物件 | — | 來源 OSM 開放標籤。字典不列舉動態鍵。 |
| `area_m2` | 整數 | m² | OSM 公園外框依投影計算的面積。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `point_method` | 文字 | — | 代表點選取方式。 |
| `point_in` | 文字 | — | 代表點落在的行政區及里。 |
| `in_listed_district` | 布林 | — | 代表點與名冊行政區是否相同。 |
| `in_listed_village` | 布林 | — | 代表點是否落在名冊任一所列里。 |

#### `$/summary`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `sites` | 整數 | 處 | 列入候選查詢的未定位場所數。 |
| `with_candidate` | 整數 | 處 | 找到 OSM 候選的名冊紀錄數。 |
| `with_exact_or_core_in_listed_village` | 整數 | 處 | 有 exact 或 core 名稱匹配且位於名冊里的紀錄數。 |

### `docs/w2-park-candidates-remaining.json`

- 用途：現行名冊中仍未定位的室外場所（2 處）與 OSM 候選。
- 產生程式：`scripts/match_osm_parks.py`。
- 輸入：現行名冊、里界與 W2 公園查詢。
- 更新：執行 `match_osm_parks`，候選須人工核對後才可寫入審核座標。
- 限制：只列目前尚未定位的場所，與 W2 歷史紀錄 `docs/w2-park-candidates.json` 分開保存。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `osm_timestamp` | 文字 | UTC | OSM 快照時間。 |
| `osm_license` | 文字 | — | 候選 OSM 資料的授權。 |
| `note` | 文字 | — | 查核補充或數值推導方式。 |
| `sites` | 陣列 | 處 | 場所筆數、場所列表或情境摘要，依資料層級。 |
| `summary` | 物件 | — | 計數或按策略彙整的種子統計。 |

#### `$/sites/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | 文字 | — | 此記錄的識別碼。 |
| `name` | 文字 | — | 供顯示的名稱。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `address` | 文字 | — | 來源門牌或位置描述。 |
| `capacity` | 整數 | 人 | 名冊列出的容納人數，未知留空。 |
| `review` | 文字 | — | 候選報告的人工審核狀態。 |
| `candidates` | 陣列 | — | 候選資料來源，或某筆名冊位置的 OSM 候選陣列。 |

#### `$/sites/*/candidates/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `osm` | 文字 | — | OSM 來源或形如 type/id 的物件識別。 |
| `osm_url` | 文字 | — | OSM 候選物件的網址。 |
| `osm_name` | 文字 | — | OSM 來源名稱。 |
| `name_match` | 文字 | — | 名稱比對級別或名冊位置描述配對。 |
| `tags` | 物件 | — | 來源 OSM 開放標籤。字典不列舉動態鍵。 |
| `area_m2` | 整數 | m² | OSM 公園外框依投影計算的面積。 |
| `lat` | 數值 | 度 | WGS84 緯度。 |
| `lon` | 數值 | 度 | WGS84 經度。 |
| `point_method` | 文字 | — | 代表點選取方式。 |
| `point_in` | 文字 | — | 代表點落在的行政區及里。 |
| `in_listed_district` | 布林 | — | 代表點與名冊行政區是否相同。 |
| `in_listed_village` | 布林 | — | 代表點是否落在名冊任一所列里。 |

#### `$/summary`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `sites` | 整數 | 處 | 列入候選查詢的未定位場所數。 |
| `with_candidate` | 整數 | 處 | 找到 OSM 候選的名冊紀錄數。 |
| `with_exact_or_core_in_listed_village` | 整數 | 處 | 有 exact 或 core 名稱匹配且位於名冊里的紀錄數。 |

### `docs/w3-access-villages.csv`

- 用途：各里各步行可達性組合的製圖欄位。
- 產生程式：`scripts/analyze_access.py`。
- 輸入：步行路網、名冊、OSM 公園、兩版居住起點及捷運敏感度。
- 更新：重跑 `access`。
- 限制：步行時間依固定速度估算。未納入震後損壞、排隊或入口查核。

#### `CSV`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `boundary_code` | 文字 | — | 里界圖 CPTVID，以文字保存。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `refuge_statarea_walking_mean_min` | 數值 | 分鐘 | 立即避險、發布區起點、一般步速的平均步行時間。 |
| `refuge_statarea_walking_within_5` | 數值 | 比例 | 立即避險、發布區起點、一般步速在 5 分鐘內可到達人口比例。 |
| `refuge_statarea_walking_within_10` | 數值 | 比例 | 立即避險、發布區起點、一般步速在 10 分鐘內可到達人口比例。 |
| `refuge_statarea_walking_within_15` | 數值 | 比例 | 立即避險、發布區起點、一般步速在 15 分鐘內可到達人口比例。 |
| `refuge_statarea_slow_mean_min` | 數值 | 分鐘 | 立即避險、發布區起點、慢速的平均步行時間。 |
| `refuge_statarea_slow_within_5` | 數值 | 比例 | 立即避險、發布區起點、慢速在 5 分鐘內可到達人口比例。 |
| `refuge_statarea_slow_within_10` | 數值 | 比例 | 立即避險、發布區起點、慢速在 10 分鐘內可到達人口比例。 |
| `refuge_statarea_slow_within_15` | 數值 | 比例 | 立即避險、發布區起點、慢速在 15 分鐘內可到達人口比例。 |
| `refuge_all_nodes_walking_mean_min` | 數值 | 分鐘 | 立即避險、里內節點對照、一般步速的平均步行時間。 |
| `refuge_all_nodes_walking_within_5` | 數值 | 比例 | 立即避險、里內節點對照、一般步速在 5 分鐘內可到達人口比例。 |
| `refuge_all_nodes_walking_within_10` | 數值 | 比例 | 立即避險、里內節點對照、一般步速在 10 分鐘內可到達人口比例。 |
| `refuge_all_nodes_walking_within_15` | 數值 | 比例 | 立即避險、里內節點對照、一般步速在 15 分鐘內可到達人口比例。 |
| `refuge_all_nodes_slow_mean_min` | 數值 | 分鐘 | 立即避險、里內節點對照、慢速的平均步行時間。 |
| `refuge_all_nodes_slow_within_5` | 數值 | 比例 | 立即避險、里內節點對照、慢速在 5 分鐘內可到達人口比例。 |
| `refuge_all_nodes_slow_within_10` | 數值 | 比例 | 立即避險、里內節點對照、慢速在 10 分鐘內可到達人口比例。 |
| `refuge_all_nodes_slow_within_15` | 數值 | 比例 | 立即避險、里內節點對照、慢速在 15 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_statarea_walking_mean_min` | 數值 | 分鐘 | 含學校操場、發布區起點、一般步速的平均步行時間。 |
| `refuge_with_school_grounds_statarea_walking_within_5` | 數值 | 比例 | 含學校操場、發布區起點、一般步速在 5 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_statarea_walking_within_10` | 數值 | 比例 | 含學校操場、發布區起點、一般步速在 10 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_statarea_walking_within_15` | 數值 | 比例 | 含學校操場、發布區起點、一般步速在 15 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_statarea_slow_mean_min` | 數值 | 分鐘 | 含學校操場、發布區起點、慢速的平均步行時間。 |
| `refuge_with_school_grounds_statarea_slow_within_5` | 數值 | 比例 | 含學校操場、發布區起點、慢速在 5 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_statarea_slow_within_10` | 數值 | 比例 | 含學校操場、發布區起點、慢速在 10 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_statarea_slow_within_15` | 數值 | 比例 | 含學校操場、發布區起點、慢速在 15 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_all_nodes_walking_mean_min` | 數值 | 分鐘 | 含學校操場、里內節點對照、一般步速的平均步行時間。 |
| `refuge_with_school_grounds_all_nodes_walking_within_5` | 數值 | 比例 | 含學校操場、里內節點對照、一般步速在 5 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_all_nodes_walking_within_10` | 數值 | 比例 | 含學校操場、里內節點對照、一般步速在 10 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_all_nodes_walking_within_15` | 數值 | 比例 | 含學校操場、里內節點對照、一般步速在 15 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_all_nodes_slow_mean_min` | 數值 | 分鐘 | 含學校操場、里內節點對照、慢速的平均步行時間。 |
| `refuge_with_school_grounds_all_nodes_slow_within_5` | 數值 | 比例 | 含學校操場、里內節點對照、慢速在 5 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_all_nodes_slow_within_10` | 數值 | 比例 | 含學校操場、里內節點對照、慢速在 10 分鐘內可到達人口比例。 |
| `refuge_with_school_grounds_all_nodes_slow_within_15` | 數值 | 比例 | 含學校操場、里內節點對照、慢速在 15 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_statarea_walking_mean_min` | 數值 | 分鐘 | 含具名 OSM 公園、發布區起點、一般步速的平均步行時間。 |
| `refuge_with_osm_parks_statarea_walking_within_5` | 數值 | 比例 | 含具名 OSM 公園、發布區起點、一般步速在 5 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_statarea_walking_within_10` | 數值 | 比例 | 含具名 OSM 公園、發布區起點、一般步速在 10 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_statarea_walking_within_15` | 數值 | 比例 | 含具名 OSM 公園、發布區起點、一般步速在 15 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_statarea_slow_mean_min` | 數值 | 分鐘 | 含具名 OSM 公園、發布區起點、慢速的平均步行時間。 |
| `refuge_with_osm_parks_statarea_slow_within_5` | 數值 | 比例 | 含具名 OSM 公園、發布區起點、慢速在 5 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_statarea_slow_within_10` | 數值 | 比例 | 含具名 OSM 公園、發布區起點、慢速在 10 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_statarea_slow_within_15` | 數值 | 比例 | 含具名 OSM 公園、發布區起點、慢速在 15 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_nodes_walking_mean_min` | 數值 | 分鐘 | 含具名 OSM 公園、里內節點對照、一般步速的平均步行時間。 |
| `refuge_with_osm_parks_all_nodes_walking_within_5` | 數值 | 比例 | 含具名 OSM 公園、里內節點對照、一般步速在 5 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_nodes_walking_within_10` | 數值 | 比例 | 含具名 OSM 公園、里內節點對照、一般步速在 10 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_nodes_walking_within_15` | 數值 | 比例 | 含具名 OSM 公園、里內節點對照、一般步速在 15 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_nodes_slow_mean_min` | 數值 | 分鐘 | 含具名 OSM 公園、里內節點對照、慢速的平均步行時間。 |
| `refuge_with_osm_parks_all_nodes_slow_within_5` | 數值 | 比例 | 含具名 OSM 公園、里內節點對照、慢速在 5 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_nodes_slow_within_10` | 數值 | 比例 | 含具名 OSM 公園、里內節點對照、慢速在 10 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_nodes_slow_within_15` | 數值 | 比例 | 含具名 OSM 公園、里內節點對照、慢速在 15 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_statarea_walking_mean_min` | 數值 | 分鐘 | 含具名與未命名 OSM 公園、發布區起點、一般步速的平均步行時間。 |
| `refuge_with_osm_parks_all_statarea_walking_within_5` | 數值 | 比例 | 含具名與未命名 OSM 公園、發布區起點、一般步速在 5 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_statarea_walking_within_10` | 數值 | 比例 | 含具名與未命名 OSM 公園、發布區起點、一般步速在 10 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_statarea_walking_within_15` | 數值 | 比例 | 含具名與未命名 OSM 公園、發布區起點、一般步速在 15 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_statarea_slow_mean_min` | 數值 | 分鐘 | 含具名與未命名 OSM 公園、發布區起點、慢速的平均步行時間。 |
| `refuge_with_osm_parks_all_statarea_slow_within_5` | 數值 | 比例 | 含具名與未命名 OSM 公園、發布區起點、慢速在 5 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_statarea_slow_within_10` | 數值 | 比例 | 含具名與未命名 OSM 公園、發布區起點、慢速在 10 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_statarea_slow_within_15` | 數值 | 比例 | 含具名與未命名 OSM 公園、發布區起點、慢速在 15 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_all_nodes_walking_mean_min` | 數值 | 分鐘 | 含具名與未命名 OSM 公園、里內節點對照、一般步速的平均步行時間。 |
| `refuge_with_osm_parks_all_all_nodes_walking_within_5` | 數值 | 比例 | 含具名與未命名 OSM 公園、里內節點對照、一般步速在 5 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_all_nodes_walking_within_10` | 數值 | 比例 | 含具名與未命名 OSM 公園、里內節點對照、一般步速在 10 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_all_nodes_walking_within_15` | 數值 | 比例 | 含具名與未命名 OSM 公園、里內節點對照、一般步速在 15 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_all_nodes_slow_mean_min` | 數值 | 分鐘 | 含具名與未命名 OSM 公園、里內節點對照、慢速的平均步行時間。 |
| `refuge_with_osm_parks_all_all_nodes_slow_within_5` | 數值 | 比例 | 含具名與未命名 OSM 公園、里內節點對照、慢速在 5 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_all_nodes_slow_within_10` | 數值 | 比例 | 含具名與未命名 OSM 公園、里內節點對照、慢速在 10 分鐘內可到達人口比例。 |
| `refuge_with_osm_parks_all_all_nodes_slow_within_15` | 數值 | 比例 | 含具名與未命名 OSM 公園、里內節點對照、慢速在 15 分鐘內可到達人口比例。 |

### `docs/w3-access.json`

- 用途：全市步行可達性摘要。
- 產生程式：`scripts/analyze_access.py`。
- 輸入：步行路網、名冊、OSM 公園、兩版居住起點及捷運敏感度。
- 更新：重跑 `access`。
- 限制：步行時間依固定速度估算。未納入震後損壞、排隊或入口查核。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `method` | 文字 | — | 選擇、核對或分配所用方法。 |
| `walking_graph_timestamp` | 文字 | UTC | 輸入步行路網的 OSM 快照時間。 |
| `snap_limit_m` | 整數 | m | 目的地接入路網最大直線距離。 |
| `thresholds_min` | 陣列 | 分鐘 | 步行可達性使用的時間門檻。 |
| `base_case` | 物件 | — | 基準目的地、起點與步行速度組合。 |
| `destination_sets` | 物件 | — | 各目的地情境的路網吸附統計。 |
| `results` | 陣列 | — | 依情境組合計算的結果陣列。 |
| `farthest_villages_base` | 陣列 | — | 基準情境平均步行較久的里別。 |
| `limits` | 陣列 | — | 分析或查核限制文字。 |

#### `$/results/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `destinations` | 文字 | — | 目的地組合識別碼。 |
| `origins` | 文字 | — | 使用一級發布區或里內節點對照的組合鍵。 |
| `speed` | 文字 | — | 步速組合識別碼。 |
| `speed_mps` | 數值 | m/s | 步行速度。 |
| `city` | 物件 | — | 全市按需求人口加權的步行時間統計。 |
| `districts` | 物件 | — | 按行政區索引的統計。 |
| `nearest_population_by_destination` | 物件 | 人 | 依最近目的地 ID 累計分配的人口。 |

#### `$/results/*/city`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `population` | 整數 | 人 | 記錄所代表的戶籍或起點人口。 |
| `unreachable_population` | 整數 | 人 | 沒有接上任何目的地的人口。 |
| `mean_minutes` | 數值 | 分鐘 | 按人口加權的平均步行時間。 |
| `median_minutes` | 數值 | 分鐘 | 按人口加權的步行時間中位數。 |
| `p95_minutes` | 數值 | 分鐘 | 按人口加權的步行時間第 95 百分位。 |
| `share_within_5` | 數值 | 比例 | 5 分鐘內可到達的人口比例。 |
| `share_within_10` | 數值 | 比例 | 10 分鐘內可到達的人口比例。 |
| `share_within_15` | 數值 | 比例 | 15 分鐘內可到達的人口比例。 |
| `daytime_mrt_weighted` | 物件 | — | 以捷運敏感度人口加權的可達性。 |

#### `$/results/*/districts/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `population` | 整數 | 人 | 記錄所代表的戶籍或起點人口。 |
| `mean_minutes` | 數值 | 分鐘 | 按人口加權的平均步行時間。 |
| `share_within_5` | 數值 | 比例 | 5 分鐘內可到達的人口比例。 |
| `share_within_10` | 數值 | 比例 | 10 分鐘內可到達的人口比例。 |
| `share_within_15` | 數值 | 比例 | 15 分鐘內可到達的人口比例。 |

#### `$/destination_sets/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `label` | 文字 | — | 結果的顯示名稱。 |
| `sites` | 整數 | 處 | 場所筆數、場所列表或情境摘要，依資料層級。 |
| `osm_parks` | 整數 | 處 | 加入敏感度目的地的 OSM 公園數。 |
| `snapped` | 整數 | 處 | 接入路網的目的地數。 |
| `unsnapped` | 陣列 | — | 找不到合格路網節點的場所 ID。 |
| `max_snap_gap_m` | 數值 | m | 目的地至所接路網節點的最大直線距離。 |

#### `$/farthest_villages_base/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `mean_minutes` | 數值 | 分鐘 | 按人口加權的平均步行時間。 |
| `max_minutes` | 數值 | 分鐘 | 該里最大步行時間。 |
| `share_within_15` | 數值 | 比例 | 15 分鐘內可到達的人口比例。 |
| `nearest_destinations` | 陣列 | — | 含該里最近目的地的識別清單。 |

### `docs/w3-supply-villages.csv`

- 用途：各里全開設情境的一般步速需求及未安置。
- 產生程式：`scripts/analyze_supply.py`。
- 輸入：名冊、步行路網及一級發布區加權起點。
- 更新：重跑 `supply`。
- 限制：就近優先及開設抽樣是分析假設。未知容量不計，需求與安置不是實況。

#### `CSV`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `boundary_code` | 文字 | — | 里界圖 CPTVID，以文字保存。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `village` | 文字 | — | 里名。名冊可記多個服務里。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `refuge_10pct_15min_demand` | 整數 | 人 | 立即避險，避難比例 10%，步行上限 15 分鐘的需求人數。 |
| `refuge_10pct_15min_unplaced` | 整數 | 人 | 立即避險，避難比例 10%，步行上限 15 分鐘的未安置人數。 |
| `refuge_10pct_30min_demand` | 整數 | 人 | 立即避險，避難比例 10%，步行上限 30 分鐘的需求人數。 |
| `refuge_10pct_30min_unplaced` | 整數 | 人 | 立即避險，避難比例 10%，步行上限 30 分鐘的未安置人數。 |
| `refuge_30pct_15min_demand` | 整數 | 人 | 立即避險，避難比例 30%，步行上限 15 分鐘的需求人數。 |
| `refuge_30pct_15min_unplaced` | 整數 | 人 | 立即避險，避難比例 30%，步行上限 15 分鐘的未安置人數。 |
| `refuge_30pct_30min_demand` | 整數 | 人 | 立即避險，避難比例 30%，步行上限 30 分鐘的需求人數。 |
| `refuge_30pct_30min_unplaced` | 整數 | 人 | 立即避險，避難比例 30%，步行上限 30 分鐘的未安置人數。 |
| `refuge_50pct_15min_demand` | 整數 | 人 | 立即避險，避難比例 50%，步行上限 15 分鐘的需求人數。 |
| `refuge_50pct_15min_unplaced` | 整數 | 人 | 立即避險，避難比例 50%，步行上限 15 分鐘的未安置人數。 |
| `refuge_50pct_30min_demand` | 整數 | 人 | 立即避險，避難比例 50%，步行上限 30 分鐘的需求人數。 |
| `refuge_50pct_30min_unplaced` | 整數 | 人 | 立即避險，避難比例 50%，步行上限 30 分鐘的未安置人數。 |
| `shelter_10pct_15min_demand` | 整數 | 人 | 收容，避難比例 10%，步行上限 15 分鐘的需求人數。 |
| `shelter_10pct_15min_unplaced` | 整數 | 人 | 收容，避難比例 10%，步行上限 15 分鐘的未安置人數。 |
| `shelter_10pct_30min_demand` | 整數 | 人 | 收容，避難比例 10%，步行上限 30 分鐘的需求人數。 |
| `shelter_10pct_30min_unplaced` | 整數 | 人 | 收容，避難比例 10%，步行上限 30 分鐘的未安置人數。 |
| `shelter_30pct_15min_demand` | 整數 | 人 | 收容，避難比例 30%，步行上限 15 分鐘的需求人數。 |
| `shelter_30pct_15min_unplaced` | 整數 | 人 | 收容，避難比例 30%，步行上限 15 分鐘的未安置人數。 |
| `shelter_30pct_30min_demand` | 整數 | 人 | 收容，避難比例 30%，步行上限 30 分鐘的需求人數。 |
| `shelter_30pct_30min_unplaced` | 整數 | 人 | 收容，避難比例 30%，步行上限 30 分鐘的未安置人數。 |
| `shelter_50pct_15min_demand` | 整數 | 人 | 收容，避難比例 50%，步行上限 15 分鐘的需求人數。 |
| `shelter_50pct_15min_unplaced` | 整數 | 人 | 收容，避難比例 50%，步行上限 15 分鐘的未安置人數。 |
| `shelter_50pct_30min_demand` | 整數 | 人 | 收容，避難比例 50%，步行上限 30 分鐘的需求人數。 |
| `shelter_50pct_30min_unplaced` | 整數 | 人 | 收容，避難比例 50%，步行上限 30 分鐘的未安置人數。 |

### `docs/w3-supply.json`

- 用途：全市供需缺口與分配結果。
- 產生程式：`scripts/analyze_supply.py`。
- 輸入：名冊、步行路網及一級發布區加權起點。
- 更新：重跑 `supply`。
- 限制：就近優先及開設抽樣是分析假設。未知容量不計，需求與安置不是實況。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `method` | 文字 | — | 選擇、核對或分配所用方法。 |
| `origins` | 文字 | — | 使用的居住起點資料檔名。 |
| `seeds_for_partial_opening` | 整數 | 組 | 部分場所開設情境使用的固定種子數。 |
| `sites` | 物件 | 處 | 場所筆數、場所列表或情境摘要，依資料層級。 |
| `results` | 陣列 | — | 依情境組合計算的結果陣列。 |
| `districts_map_case` | 物件 | — | 地圖用途的情境參數及各區結果。 |
| `limits` | 陣列 | — | 分析或查核限制文字。 |

#### `$/results/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `scenario` | 文字 | — | 立即避險或收容情境識別。 |
| `evacuation_rate` | 數值 | 比例 | 戶籍人口假設需避難的比例。 |
| `opening_rate` | 數值 | 比例 | 收容情境假設開設的場所比例。 |
| `speed` | 文字 | — | 步速組合識別碼。 |
| `limit_min` | 整數 | 分鐘 | 允許的最長步行時間。 |
| `runs` | 整數 | 次 | 此組合的模擬次數。 |
| `demand` | 整數 | 人 | 情境的避難需求，或需求參數物件。 |
| `placed` | 整數 | 人 | 步行時間內且有名冊容量可安置的人數。 |
| `unplaced` | 整數 | 人 | 需求中未在步行時間與容量限制內安置的人數。 |
| `unplaced_share` | 數值 | 比例 | 未安置人數除以需求。 |
| `capacity_open` | 整數 | 人 | 本次視為開設場所的名冊容量合計。 |
| `sites_open` | 整數 | 處 | 本次視為開設的場所數。 |
| `sites_full` | 整數／數值 | 處 | 分配後達名冊容量的處數，多種子時取平均。 |
| `mean_minutes_placed` | 數值 | 分鐘 | 已安置者的平均步行時間。 |
| `unplaced_share_min` | 數值 | 比例 | 多種子模擬中的最低未安置比例。 |
| `unplaced_share_max` | 數值 | 比例 | 多種子模擬中的最高未安置比例。 |

#### `$/sites/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `sites` | 整數 | 處 | 場所筆數、場所列表或情境摘要，依資料層級。 |
| `capacity_total` | 整數 | 人 | 可計入的名冊容量合計。 |
| `capacity_unknown_counted_as_zero` | 陣列 | — | 未知容量且未計入總數的場所 ID。 |
| `unsnapped` | 陣列 | — | 找不到合格路網節點的場所 ID。 |

#### `$/districts_map_case/districts/*/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `demand` | 整數 | 人 | 情境的避難需求，或需求參數物件。 |
| `unplaced` | 整數 | 人 | 需求中未在步行時間與容量限制內安置的人數。 |
| `unplaced_share` | 數值 | 比例 | 未安置人數除以需求。 |

### `docs/w4-daan-experiment-no-SA106-0038.json`

- 用途：大安區 A／B／C 實驗完整結果，排除和平實驗國小 SA106-0038 的敏感度版。
- 產生程式：`scripts/run_daan_experiment.py`。
- 輸入：大安區及緩衝路網、名冊容量、里界、一級發布區起點與固定種子。
- 更新：重跑 `daan_without_sa106_0038`。
- 限制：假設場所開設及隨機封路。只用大安區需求與場所，種子範圍非信賴區間。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `description` | 文字 | — | 資料、情境或來源標籤的說明。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `network` | 物件 | — | 大安區含緩衝範圍的路網資料。 |
| `shelters` | 物件 | — | 實驗使用的場所與名冊容量摘要。 |
| `demand` | 物件 | 人 | 情境的避難需求，或需求參數物件。 |
| `grid` | 物件 | — | 實驗參數組合及種子。 |
| `assumptions` | 陣列 | — | 實驗假設清單。 |
| `cases` | 陣列 | — | 各道路、需求與 App 使用率組合。 |
| `rows` | 陣列 | — | 各組合、種子及策略的單次模擬列。 |

#### `$/network`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `osm_timestamp` | 文字 | UTC | OSM 快照時間。 |
| `bbox_with_buffer` | 陣列 | 度 | 含緩衝區的邊界框，順序為西、南、東、北。 |
| `buffer_deg` | 數值 | 度 | 大安區分析範圍外擴的角度。 |
| `nodes` | 整數 | 節點 | 路網節點陣列或分析路網節點數。 |
| `edges` | 整數 | 路段 | 路網路段陣列或分析路網路段數。 |
| `forward_check_max_difference_m` | 數值 | m | 反向樹與正向 Dijkstra 查核的最大距離差。 |

#### `$/shelters`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `excluded` | 陣列 | — | 不納入的名冊 ID 或篩選排除統計，依資料層級。 |
| `count` | 整數 | 處 | 納入且接上路網的場所數。 |
| `capacity_total` | 整數 | 人 | 可計入的名冊容量合計。 |
| `capacity_unknown` | 陣列 | — | 名冊容量未知的場所 ID。 |
| `entrance_verified` | 整數 | — | 入口是否已查核，快照未經入口查核。 |
| `unsnapped` | 陣列 | — | 找不到合格路網節點的場所 ID。 |
| `max_snap_gap_m` | 數值 | m | 目的地至所接路網節點的最大直線距離。 |

#### `$/demand`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `start_points` | 整數 | 點 | 大安區的居住起點數。 |

#### `$/grid`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `evacuation_rates` | 陣列 | 比例 | 實驗使用的避難比例陣列。 |
| `app_rates` | 陣列 | 比例 | 實驗使用的 App 使用率陣列。 |
| `road_states` | 物件 | — | 各道路情境的真實阻斷及錯誤回報比例。 |
| `reported_share_of_true_blockages` | 數值 | 比例 | 真實阻斷被回報的抽樣比例。 |
| `accessible_rate` | 數值 | 比例 | 有無障礙需求的組別抽樣比例。 |
| `max_extra_minutes` | 整數 | 分鐘 | 相較於最近場所可額外步行的上限。 |
| `seeds` | 陣列 | 組 | 模擬的亂數種子清單或摘要的種子數。 |

#### `$/cases/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `road_state` | 文字 | — | 無阻斷、阻斷或另有錯誤回報的情境鍵。 |
| `evacuation_rate` | 數值 | 比例 | 戶籍人口假設需避難的比例。 |
| `app_rate` | 數值 | 比例 | 實驗中的 App 使用者比例。 |
| `blocked_rate` | 數值 | 比例 | 實驗的真實路段阻斷率。 |
| `false_report_rate` | 數值 | 比例 | 實驗的錯誤回報率。 |
| `accessible_rate` | 數值 | 比例 | 有無障礙需求的組別抽樣比例。 |
| `summary` | 陣列 | — | 計數或按策略彙整的種子統計。 |

#### `$/cases/*/summary/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `strategy` | 文字 | — | 實驗策略 A、B 或 C。 |
| `seeds` | 整數 | 組 | 模擬的亂數種子清單或摘要的種子數。 |
| `unassigned_rate` | 物件 | 比例 | 未有分配結果的人數除以總需求，含各種子的平均、最小值、最大值。 |
| `general_unassigned_rate` | 物件 | 比例 | 一般需求未獲分配的人數占一般需求的比例，含各種子的平均、最小值、最大值。 |
| `within_capacity_people` | 物件 | 人 | 有已知容量的場所中，分配人數與容量逐處取較低後加總，含各種子的平均、最小值、最大值。 |
| `danger_exposure_share` | 物件 | 比例 | 分配路線經過真實阻斷的人數占已分配人數的比例，含各種子的平均、最小值、最大值。 |
| `over_capacity_people` | 物件 | 人 | 各場所超出名冊容量的人數合計，含各種子的平均、最小值、最大值。 |
| `overloaded_shelters` | 物件 | 處 | 超出名冊容量的場所數，含各種子的平均、最小值、最大值。 |
| `danger_exposure_people` | 物件 | 人 | 分配路線經過真實阻斷的人數，含各種子的平均、最小值、最大值。 |
| `mean_minutes` | 物件 | 分鐘 | 按人口加權的平均步行時間，含各種子的平均、最小值、最大值。 |
| `p95_minutes` | 物件 | 分鐘 | 按人口加權的步行時間第 95 百分位，含各種子的平均、最小值、最大值。 |
| `paired_mean_minutes` | 物件 | 分鐘 | 共同安置者按人加權的平均步行時間，含各種子的平均、最小值、最大值。 |
| `paired_p95_minutes` | 物件 | 分鐘 | 共同安置者按人加權的步行時間第 95 百分位，含各種子的平均、最小值、最大值。 |
| `paired_extra_minutes` | 物件 | 分鐘 | 共同安置者相對於策略 A 的平均額外步行時間，含各種子的平均、最小值、最大值。 |
| `accessible_success_rate` | 物件 | 比例 | 無障礙需求組別獲安置人數除以該類組別需求人數，含各種子的平均、最小值、最大值。 |

#### `$/rows/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `road_state` | 文字 | — | 無阻斷、阻斷或另有錯誤回報的情境鍵。 |
| `evacuation_rate` | 數值 | 比例 | 戶籍人口假設需避難的比例。 |
| `app_rate` | 數值 | 比例 | 實驗中的 App 使用者比例。 |
| `strategy` | 文字 | — | 實驗策略 A、B 或 C。 |
| `seed` | 整數 | — | 單次模擬的固定亂數種子。 |
| `demand` | 整數 | 人 | 情境的避難需求，或需求參數物件。 |
| `groups` | 整數 | 組 | 模擬中的需求群組數。 |
| `assigned` | 整數 | 人 | 策略分配到任一場所的人數，含超載。 |
| `unassigned_rate` | 數值 | 比例 | 未有分配結果的人數除以總需求。 |
| `over_capacity_people` | 整數 | 人 | 各場所超出名冊容量的人數合計。 |
| `overloaded_shelters` | 整數 | 處 | 超出名冊容量的場所數。 |
| `general_unassigned_rate` | 數值 | 比例 | 一般需求未獲分配的人數占一般需求的比例。 |
| `within_capacity_people` | 整數 | 人 | 有已知容量的場所中，分配人數與容量逐處取較低後加總。 |
| `danger_exposure_people` | 整數 | 人 | 分配路線經過真實阻斷的人數。 |
| `danger_exposure_share` | 數值 | 比例 | 分配路線經過真實阻斷的人數占已分配人數的比例。 |
| `mean_minutes` | 數值 | 分鐘 | 按人口加權的平均步行時間。 |
| `p95_minutes` | 數值 | 分鐘 | 按人口加權的步行時間第 95 百分位。 |
| `accessible_demand` | 整數 | 人 | 含無障礙需求成員的全組人數合計。 |
| `accessible_success_rate` | 數值 | 比例 | 無障礙需求組別獲安置人數除以該類組別需求人數。 |
| `true_blocked_edges` | 整數 | 路段 | 模擬真實阻斷路段數。 |
| `reported_edges` | 整數 | 路段 | 模擬收到回報的路段數。 |
| `false_report_edges` | 整數 | 路段 | 收到錯誤回報的路段數。 |
| `common_people` | 整數 | 人 | 三種策略皆有獲分配的共同安置人數。 |
| `paired_mean_minutes` | 數值 | 分鐘 | 共同安置者按人加權的平均步行時間。 |
| `paired_p95_minutes` | 數值 | 分鐘 | 共同安置者按人加權的步行時間第 95 百分位。 |
| `paired_extra_minutes` | 數值 | 分鐘 | 共同安置者相對於策略 A 的平均額外步行時間。 |

### `docs/w4-daan-experiment.json`

- 用途：大安區 A／B／C 實驗完整結果，納入符合條件的大安區場所的完整版。
- 產生程式：`scripts/run_daan_experiment.py`。
- 輸入：大安區及緩衝路網、名冊容量、里界、一級發布區起點與固定種子。
- 更新：重跑 `daan`。
- 限制：假設場所開設及隨機封路。只用大安區需求與場所，種子範圍非信賴區間。

#### `$`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `description` | 文字 | — | 資料、情境或來源標籤的說明。 |
| `district` | 文字 | — | 臺北市行政區名。 |
| `network` | 物件 | — | 大安區含緩衝範圍的路網資料。 |
| `shelters` | 物件 | — | 實驗使用的場所與名冊容量摘要。 |
| `demand` | 物件 | 人 | 情境的避難需求，或需求參數物件。 |
| `grid` | 物件 | — | 實驗參數組合及種子。 |
| `assumptions` | 陣列 | — | 實驗假設清單。 |
| `cases` | 陣列 | — | 各道路、需求與 App 使用率組合。 |
| `rows` | 陣列 | — | 各組合、種子及策略的單次模擬列。 |

#### `$/network`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `osm_timestamp` | 文字 | UTC | OSM 快照時間。 |
| `bbox_with_buffer` | 陣列 | 度 | 含緩衝區的邊界框，順序為西、南、東、北。 |
| `buffer_deg` | 數值 | 度 | 大安區分析範圍外擴的角度。 |
| `nodes` | 整數 | 節點 | 路網節點陣列或分析路網節點數。 |
| `edges` | 整數 | 路段 | 路網路段陣列或分析路網路段數。 |
| `forward_check_max_difference_m` | 數值 | m | 反向樹與正向 Dijkstra 查核的最大距離差。 |

#### `$/shelters`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `excluded` | 陣列 | — | 不納入的名冊 ID 或篩選排除統計，依資料層級。 |
| `count` | 整數 | 處 | 納入且接上路網的場所數。 |
| `capacity_total` | 整數 | 人 | 可計入的名冊容量合計。 |
| `capacity_unknown` | 陣列 | — | 名冊容量未知的場所 ID。 |
| `entrance_verified` | 整數 | — | 入口是否已查核，快照未經入口查核。 |
| `unsnapped` | 陣列 | — | 找不到合格路網節點的場所 ID。 |
| `max_snap_gap_m` | 數值 | m | 目的地至所接路網節點的最大直線距離。 |

#### `$/demand`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `stat_month` | 文字 | 年月 | 戶籍人口或捷運資料的統計期別。 |
| `registered_population` | 整數 | 人 | 戶籍總人口。 |
| `start_points` | 整數 | 點 | 大安區的居住起點數。 |

#### `$/grid`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `evacuation_rates` | 陣列 | 比例 | 實驗使用的避難比例陣列。 |
| `app_rates` | 陣列 | 比例 | 實驗使用的 App 使用率陣列。 |
| `road_states` | 物件 | — | 各道路情境的真實阻斷及錯誤回報比例。 |
| `reported_share_of_true_blockages` | 數值 | 比例 | 真實阻斷被回報的抽樣比例。 |
| `accessible_rate` | 數值 | 比例 | 有無障礙需求的組別抽樣比例。 |
| `max_extra_minutes` | 整數 | 分鐘 | 相較於最近場所可額外步行的上限。 |
| `seeds` | 陣列 | 組 | 模擬的亂數種子清單或摘要的種子數。 |

#### `$/cases/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `road_state` | 文字 | — | 無阻斷、阻斷或另有錯誤回報的情境鍵。 |
| `evacuation_rate` | 數值 | 比例 | 戶籍人口假設需避難的比例。 |
| `app_rate` | 數值 | 比例 | 實驗中的 App 使用者比例。 |
| `blocked_rate` | 數值 | 比例 | 實驗的真實路段阻斷率。 |
| `false_report_rate` | 數值 | 比例 | 實驗的錯誤回報率。 |
| `accessible_rate` | 數值 | 比例 | 有無障礙需求的組別抽樣比例。 |
| `summary` | 陣列 | — | 計數或按策略彙整的種子統計。 |

#### `$/cases/*/summary/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `strategy` | 文字 | — | 實驗策略 A、B 或 C。 |
| `seeds` | 整數 | 組 | 模擬的亂數種子清單或摘要的種子數。 |
| `unassigned_rate` | 物件 | 比例 | 未有分配結果的人數除以總需求，含各種子的平均、最小值、最大值。 |
| `general_unassigned_rate` | 物件 | 比例 | 一般需求未獲分配的人數占一般需求的比例，含各種子的平均、最小值、最大值。 |
| `within_capacity_people` | 物件 | 人 | 有已知容量的場所中，分配人數與容量逐處取較低後加總，含各種子的平均、最小值、最大值。 |
| `danger_exposure_share` | 物件 | 比例 | 分配路線經過真實阻斷的人數占已分配人數的比例，含各種子的平均、最小值、最大值。 |
| `over_capacity_people` | 物件 | 人 | 各場所超出名冊容量的人數合計，含各種子的平均、最小值、最大值。 |
| `overloaded_shelters` | 物件 | 處 | 超出名冊容量的場所數，含各種子的平均、最小值、最大值。 |
| `danger_exposure_people` | 物件 | 人 | 分配路線經過真實阻斷的人數，含各種子的平均、最小值、最大值。 |
| `mean_minutes` | 物件 | 分鐘 | 按人口加權的平均步行時間，含各種子的平均、最小值、最大值。 |
| `p95_minutes` | 物件 | 分鐘 | 按人口加權的步行時間第 95 百分位，含各種子的平均、最小值、最大值。 |
| `paired_mean_minutes` | 物件 | 分鐘 | 共同安置者按人加權的平均步行時間，含各種子的平均、最小值、最大值。 |
| `paired_p95_minutes` | 物件 | 分鐘 | 共同安置者按人加權的步行時間第 95 百分位，含各種子的平均、最小值、最大值。 |
| `paired_extra_minutes` | 物件 | 分鐘 | 共同安置者相對於策略 A 的平均額外步行時間，含各種子的平均、最小值、最大值。 |
| `accessible_success_rate` | 物件 | 比例 | 無障礙需求組別獲安置人數除以該類組別需求人數，含各種子的平均、最小值、最大值。 |

#### `$/rows/*`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `road_state` | 文字 | — | 無阻斷、阻斷或另有錯誤回報的情境鍵。 |
| `evacuation_rate` | 數值 | 比例 | 戶籍人口假設需避難的比例。 |
| `app_rate` | 數值 | 比例 | 實驗中的 App 使用者比例。 |
| `strategy` | 文字 | — | 實驗策略 A、B 或 C。 |
| `seed` | 整數 | — | 單次模擬的固定亂數種子。 |
| `demand` | 整數 | 人 | 情境的避難需求，或需求參數物件。 |
| `groups` | 整數 | 組 | 模擬中的需求群組數。 |
| `assigned` | 整數 | 人 | 策略分配到任一場所的人數，含超載。 |
| `unassigned_rate` | 數值 | 比例 | 未有分配結果的人數除以總需求。 |
| `over_capacity_people` | 整數 | 人 | 各場所超出名冊容量的人數合計。 |
| `overloaded_shelters` | 整數 | 處 | 超出名冊容量的場所數。 |
| `general_unassigned_rate` | 數值 | 比例 | 一般需求未獲分配的人數占一般需求的比例。 |
| `within_capacity_people` | 整數 | 人 | 有已知容量的場所中，分配人數與容量逐處取較低後加總。 |
| `danger_exposure_people` | 整數 | 人 | 分配路線經過真實阻斷的人數。 |
| `danger_exposure_share` | 數值 | 比例 | 分配路線經過真實阻斷的人數占已分配人數的比例。 |
| `mean_minutes` | 數值 | 分鐘 | 按人口加權的平均步行時間。 |
| `p95_minutes` | 數值 | 分鐘 | 按人口加權的步行時間第 95 百分位。 |
| `accessible_demand` | 整數 | 人 | 含無障礙需求成員的全組人數合計。 |
| `accessible_success_rate` | 數值 | 比例 | 無障礙需求組別獲安置人數除以該類組別需求人數。 |
| `true_blocked_edges` | 整數 | 路段 | 模擬真實阻斷路段數。 |
| `reported_edges` | 整數 | 路段 | 模擬收到回報的路段數。 |
| `false_report_edges` | 整數 | 路段 | 收到錯誤回報的路段數。 |
| `common_people` | 整數 | 人 | 三種策略皆有獲分配的共同安置人數。 |
| `paired_mean_minutes` | 數值 | 分鐘 | 共同安置者按人加權的平均步行時間。 |
| `paired_p95_minutes` | 數值 | 分鐘 | 共同安置者按人加權的步行時間第 95 百分位。 |
| `paired_extra_minutes` | 數值 | 分鐘 | 共同安置者相對於策略 A 的平均額外步行時間。 |

### `docs/w4-daan-summary-no-SA106-0038.csv`

- 用途：實驗依道路／需求／App 使用率及策略的種子摘要，排除和平實驗國小 SA106-0038 的敏感度版。
- 產生程式：`scripts/run_daan_experiment.py`。
- 輸入：大安區及緩衝路網、名冊容量、里界、一級發布區起點與固定種子。
- 更新：重跑 `daan_without_sa106_0038`。
- 限制：假設場所開設及隨機封路。只用大安區需求與場所，種子範圍非信賴區間。

#### `CSV`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `evacuation_rate` | 數值 | 比例 | 戶籍人口假設需避難的比例。 |
| `app_rate` | 數值 | 比例 | 實驗中的 App 使用者比例。 |
| `road_state` | 文字 | — | 無阻斷、阻斷或另有錯誤回報的情境鍵。 |
| `strategy` | 文字 | — | 實驗策略 A、B 或 C。 |
| `unassigned_rate_mean` | 數值 | 比例 | 未有分配結果的人數除以總需求，各種子平均。 |
| `unassigned_rate_min` | 數值 | 比例 | 未有分配結果的人數除以總需求，各種子最小值。 |
| `unassigned_rate_max` | 數值 | 比例 | 未有分配結果的人數除以總需求，各種子最大值。 |
| `general_unassigned_rate_mean` | 數值 | 比例 | 一般需求未獲分配的人數占一般需求的比例，各種子平均。 |
| `general_unassigned_rate_min` | 數值 | 比例 | 一般需求未獲分配的人數占一般需求的比例，各種子最小值。 |
| `general_unassigned_rate_max` | 數值 | 比例 | 一般需求未獲分配的人數占一般需求的比例，各種子最大值。 |
| `within_capacity_people_mean` | 數值 | 人 | 有已知容量的場所中，分配人數與容量逐處取較低後加總，各種子平均。 |
| `within_capacity_people_min` | 數值 | 人 | 有已知容量的場所中，分配人數與容量逐處取較低後加總，各種子最小值。 |
| `within_capacity_people_max` | 數值 | 人 | 有已知容量的場所中，分配人數與容量逐處取較低後加總，各種子最大值。 |
| `danger_exposure_share_mean` | 數值 | 比例 | 分配路線經過真實阻斷的人數占已分配人數的比例，各種子平均。 |
| `danger_exposure_share_min` | 數值 | 比例 | 分配路線經過真實阻斷的人數占已分配人數的比例，各種子最小值。 |
| `danger_exposure_share_max` | 數值 | 比例 | 分配路線經過真實阻斷的人數占已分配人數的比例，各種子最大值。 |
| `over_capacity_people_mean` | 數值 | 人 | 各場所超出名冊容量的人數合計，各種子平均。 |
| `over_capacity_people_min` | 數值 | 人 | 各場所超出名冊容量的人數合計，各種子最小值。 |
| `over_capacity_people_max` | 數值 | 人 | 各場所超出名冊容量的人數合計，各種子最大值。 |
| `overloaded_shelters_mean` | 數值 | 處 | 超出名冊容量的場所數，各種子平均。 |
| `overloaded_shelters_min` | 數值 | 處 | 超出名冊容量的場所數，各種子最小值。 |
| `overloaded_shelters_max` | 數值 | 處 | 超出名冊容量的場所數，各種子最大值。 |
| `danger_exposure_people_mean` | 數值 | 人 | 分配路線經過真實阻斷的人數，各種子平均。 |
| `danger_exposure_people_min` | 數值 | 人 | 分配路線經過真實阻斷的人數，各種子最小值。 |
| `danger_exposure_people_max` | 數值 | 人 | 分配路線經過真實阻斷的人數，各種子最大值。 |
| `mean_minutes_mean` | 數值 | 分鐘 | 按人口加權的平均步行時間，各種子平均。 |
| `mean_minutes_min` | 數值 | 分鐘 | 按人口加權的平均步行時間，各種子最小值。 |
| `mean_minutes_max` | 數值 | 分鐘 | 按人口加權的平均步行時間，各種子最大值。 |
| `p95_minutes_mean` | 數值 | 分鐘 | 按人口加權的步行時間第 95 百分位，各種子平均。 |
| `p95_minutes_min` | 數值 | 分鐘 | 按人口加權的步行時間第 95 百分位，各種子最小值。 |
| `p95_minutes_max` | 數值 | 分鐘 | 按人口加權的步行時間第 95 百分位，各種子最大值。 |
| `paired_mean_minutes_mean` | 數值 | 分鐘 | 共同安置者按人加權的平均步行時間，各種子平均。 |
| `paired_mean_minutes_min` | 數值 | 分鐘 | 共同安置者按人加權的平均步行時間，各種子最小值。 |
| `paired_mean_minutes_max` | 數值 | 分鐘 | 共同安置者按人加權的平均步行時間，各種子最大值。 |
| `paired_p95_minutes_mean` | 數值 | 分鐘 | 共同安置者按人加權的步行時間第 95 百分位，各種子平均。 |
| `paired_p95_minutes_min` | 數值 | 分鐘 | 共同安置者按人加權的步行時間第 95 百分位，各種子最小值。 |
| `paired_p95_minutes_max` | 數值 | 分鐘 | 共同安置者按人加權的步行時間第 95 百分位，各種子最大值。 |
| `paired_extra_minutes_mean` | 數值 | 分鐘 | 共同安置者相對於策略 A 的平均額外步行時間，各種子平均。 |
| `paired_extra_minutes_min` | 數值 | 分鐘 | 共同安置者相對於策略 A 的平均額外步行時間，各種子最小值。 |
| `paired_extra_minutes_max` | 數值 | 分鐘 | 共同安置者相對於策略 A 的平均額外步行時間，各種子最大值。 |
| `accessible_success_rate_mean` | 數值 | 比例 | 無障礙需求組別獲安置人數除以該類組別需求人數，各種子平均。 |
| `accessible_success_rate_min` | 數值 | 比例 | 無障礙需求組別獲安置人數除以該類組別需求人數，各種子最小值。 |
| `accessible_success_rate_max` | 數值 | 比例 | 無障礙需求組別獲安置人數除以該類組別需求人數，各種子最大值。 |

### `docs/w4-daan-summary.csv`

- 用途：實驗依道路／需求／App 使用率及策略的種子摘要，納入符合條件的大安區場所的完整版。
- 產生程式：`scripts/run_daan_experiment.py`。
- 輸入：大安區及緩衝路網、名冊容量、里界、一級發布區起點與固定種子。
- 更新：重跑 `daan`。
- 限制：假設場所開設及隨機封路。只用大安區需求與場所，種子範圍非信賴區間。

#### `CSV`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `evacuation_rate` | 數值 | 比例 | 戶籍人口假設需避難的比例。 |
| `app_rate` | 數值 | 比例 | 實驗中的 App 使用者比例。 |
| `road_state` | 文字 | — | 無阻斷、阻斷或另有錯誤回報的情境鍵。 |
| `strategy` | 文字 | — | 實驗策略 A、B 或 C。 |
| `unassigned_rate_mean` | 數值 | 比例 | 未有分配結果的人數除以總需求，各種子平均。 |
| `unassigned_rate_min` | 數值 | 比例 | 未有分配結果的人數除以總需求，各種子最小值。 |
| `unassigned_rate_max` | 數值 | 比例 | 未有分配結果的人數除以總需求，各種子最大值。 |
| `general_unassigned_rate_mean` | 數值 | 比例 | 一般需求未獲分配的人數占一般需求的比例，各種子平均。 |
| `general_unassigned_rate_min` | 數值 | 比例 | 一般需求未獲分配的人數占一般需求的比例，各種子最小值。 |
| `general_unassigned_rate_max` | 數值 | 比例 | 一般需求未獲分配的人數占一般需求的比例，各種子最大值。 |
| `within_capacity_people_mean` | 數值 | 人 | 有已知容量的場所中，分配人數與容量逐處取較低後加總，各種子平均。 |
| `within_capacity_people_min` | 數值 | 人 | 有已知容量的場所中，分配人數與容量逐處取較低後加總，各種子最小值。 |
| `within_capacity_people_max` | 數值 | 人 | 有已知容量的場所中，分配人數與容量逐處取較低後加總，各種子最大值。 |
| `danger_exposure_share_mean` | 數值 | 比例 | 分配路線經過真實阻斷的人數占已分配人數的比例，各種子平均。 |
| `danger_exposure_share_min` | 數值 | 比例 | 分配路線經過真實阻斷的人數占已分配人數的比例，各種子最小值。 |
| `danger_exposure_share_max` | 數值 | 比例 | 分配路線經過真實阻斷的人數占已分配人數的比例，各種子最大值。 |
| `over_capacity_people_mean` | 數值 | 人 | 各場所超出名冊容量的人數合計，各種子平均。 |
| `over_capacity_people_min` | 數值 | 人 | 各場所超出名冊容量的人數合計，各種子最小值。 |
| `over_capacity_people_max` | 數值 | 人 | 各場所超出名冊容量的人數合計，各種子最大值。 |
| `overloaded_shelters_mean` | 數值 | 處 | 超出名冊容量的場所數，各種子平均。 |
| `overloaded_shelters_min` | 數值 | 處 | 超出名冊容量的場所數，各種子最小值。 |
| `overloaded_shelters_max` | 數值 | 處 | 超出名冊容量的場所數，各種子最大值。 |
| `danger_exposure_people_mean` | 數值 | 人 | 分配路線經過真實阻斷的人數，各種子平均。 |
| `danger_exposure_people_min` | 數值 | 人 | 分配路線經過真實阻斷的人數，各種子最小值。 |
| `danger_exposure_people_max` | 數值 | 人 | 分配路線經過真實阻斷的人數，各種子最大值。 |
| `mean_minutes_mean` | 數值 | 分鐘 | 按人口加權的平均步行時間，各種子平均。 |
| `mean_minutes_min` | 數值 | 分鐘 | 按人口加權的平均步行時間，各種子最小值。 |
| `mean_minutes_max` | 數值 | 分鐘 | 按人口加權的平均步行時間，各種子最大值。 |
| `p95_minutes_mean` | 數值 | 分鐘 | 按人口加權的步行時間第 95 百分位，各種子平均。 |
| `p95_minutes_min` | 數值 | 分鐘 | 按人口加權的步行時間第 95 百分位，各種子最小值。 |
| `p95_minutes_max` | 數值 | 分鐘 | 按人口加權的步行時間第 95 百分位，各種子最大值。 |
| `paired_mean_minutes_mean` | 數值 | 分鐘 | 共同安置者按人加權的平均步行時間，各種子平均。 |
| `paired_mean_minutes_min` | 數值 | 分鐘 | 共同安置者按人加權的平均步行時間，各種子最小值。 |
| `paired_mean_minutes_max` | 數值 | 分鐘 | 共同安置者按人加權的平均步行時間，各種子最大值。 |
| `paired_p95_minutes_mean` | 數值 | 分鐘 | 共同安置者按人加權的步行時間第 95 百分位，各種子平均。 |
| `paired_p95_minutes_min` | 數值 | 分鐘 | 共同安置者按人加權的步行時間第 95 百分位，各種子最小值。 |
| `paired_p95_minutes_max` | 數值 | 分鐘 | 共同安置者按人加權的步行時間第 95 百分位，各種子最大值。 |
| `paired_extra_minutes_mean` | 數值 | 分鐘 | 共同安置者相對於策略 A 的平均額外步行時間，各種子平均。 |
| `paired_extra_minutes_min` | 數值 | 分鐘 | 共同安置者相對於策略 A 的平均額外步行時間，各種子最小值。 |
| `paired_extra_minutes_max` | 數值 | 分鐘 | 共同安置者相對於策略 A 的平均額外步行時間，各種子最大值。 |
| `accessible_success_rate_mean` | 數值 | 比例 | 無障礙需求組別獲安置人數除以該類組別需求人數，各種子平均。 |
| `accessible_success_rate_min` | 數值 | 比例 | 無障礙需求組別獲安置人數除以該類組別需求人數，各種子最小值。 |
| `accessible_success_rate_max` | 數值 | 比例 | 無障礙需求組別獲安置人數除以該類組別需求人數，各種子最大值。 |

## App API 的 SQLite 資料表

以下列出 `/api/v1` 實際使用的資料表與共用限流表。SQLite 的 REAL 時間欄以 Unix epoch 秒存放，API 再轉成 UTC 字串。舊版合成演練資料另列於下。

### `sqlite:idempotency_keys`

- 用途：新版 API 寫入的重送登記。
- 產生程式：app/api_v1.py。
- 輸入：作用範圍、方法、路徑、請求鍵、請求摘要與成功結果。
- 更新：由應用程式寫入，透過版本控制、交易或清理指令更新。
- 限制：業務寫入及成功結果同一交易。到期紀錄由清理流程刪除。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `scope` | TEXT | — | 使用者等重送作用範圍。 |
| `method` | TEXT | — | HTTP 方法。 |
| `path` | TEXT | — | API 請求路徑。 |
| `key` | TEXT | — | 客戶端重送識別鍵。 |
| `request_hash` | TEXT | — | 正規化請求內容的 SHA-256。 |
| `state` | TEXT | — | in_progress 或 done。 |
| `status_code` | INTEGER | — | 成功結果的 HTTP 狀態碼。 |
| `body` | TEXT | — | 成功回應的 JSON 文字。 |
| `created_at` | REAL | Unix 秒 | 建立時間。 |
| `expires_at` | REAL | Unix 秒 | 重送紀錄到期時間。 |

### `sqlite:rate_limits`

- 用途：供新版登入、避難卡計算及舊版 API 共用的頻率限制。
- 產生程式：`app/db.py`、`app/v1_auth.py`、`app/main.py`。
- 輸入：服務端定義的限制範圍、目前時間及請求次數。
- 更新：由應用程式寫入，透過版本控制、交易或清理指令更新。
- 限制：保存固定時間窗計數，舊窗由清理工具刪除。避難卡的限流鍵以 `v1-card:` 開頭，依帳號計數。座標、計算結果、卡片標題與集合點不寫入 SQLite。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `key` | TEXT | — | 頻率限制範圍的鍵。 |
| `count` | INTEGER | 次 | 時間窗內的請求計數。 |
| `starts_at` | REAL | Unix 秒 | 計數時間窗的開始時間。 |

### `sqlite:v1_access_audit`

- 用途：帳號角色與狀態變更的稽核。
- 產生程式：app/v1_auth.py。
- 輸入：管理端帳號操作與 CLI 初始化管理員。
- 更新：由應用程式寫入，透過版本控制、交易或清理指令更新。
- 限制：含操作理由及前後快照，存取依管理權限。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `id` | INTEGER | — | 稽核列流水號。 |
| `actor` | TEXT | — | 操作者 ID 或初始化來源。 |
| `target_user_id` | TEXT | — | 被修改的安行帳號 ID。 |
| `before` | TEXT | — | 操作前狀態的 JSON 文字。 |
| `after` | TEXT | — | 操作後狀態的 JSON 文字。 |
| `reason` | TEXT | — | 操作理由。 |
| `created_at` | REAL | Unix 秒 | 建立時間。 |

### `sqlite:v1_check_ins`

- 產生程式：`app/v1_presence.py`。
- 記錄演練報到、離場與評分。每個帳號在同一事件中最多有一筆在場紀錄。GPS 樣本只供當次驗證。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `check_in_id` | TEXT | UUID | 報到主鍵。 |
| `event_id` | TEXT | UUID | 所屬演練事件。 |
| `user_id` | TEXT | UUID | 報到帳號。 |
| `shelter_id` | TEXT | — | 報到場所的名冊 ID。 |
| `shelter_name` | TEXT | — | 報到場所的名冊名稱。 |
| `route_id` | TEXT | UUID | 建立報到紀錄的路線。 |
| `method` | TEXT | — | 手動或 GPS 報到。 |
| `status` | TEXT | — | 在場、已離場或事件已結束。 |
| `arrived_at` | REAL | Unix 秒 | 伺服器登記的報到時間。 |
| `departed_at` | REAL／NULL | Unix 秒 | 離場或演練結束時間。 |
| `departure_method` | TEXT／NULL | — | 手動離場、GPS 離場或事件結束。 |
| `rating` | INTEGER／NULL | 級 | 擁擠評分。 |
| `rated_at` | REAL／NULL | Unix 秒 | 伺服器收到評分的時間。 |
| `rating_order` | INTEGER／NULL | — | 評分的收件順序，用來區分時間相同的評分。 |
| `rating_deadline` | REAL | Unix 秒 | 此筆報到的評分截止時間。 |

### `sqlite:v1_crowd_override_audit`

- 產生程式：`app/v1_presence.py`。
- 逐筆保留管理員變更。同一場所最新一筆設定到期後恢復自動。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `change_id` | INTEGER | — | 變更主鍵及登記順序。 |
| `event_id` | TEXT | UUID | 所屬演練事件。 |
| `shelter_id` | TEXT | — | 設定場所的名冊 ID。 |
| `operator_id` | TEXT | UUID | 提交設定的管理員。 |
| `action` | TEXT | — | 暫停推薦、解除擁擠限制或自動。 |
| `expires_at` | REAL／NULL | Unix 秒 | 人工設定到期時間。自動設定為空值。 |
| `reason` | TEXT | — | 管理員提交的理由。 |
| `changed_at` | REAL | Unix 秒 | 伺服器登記設定的時間。 |

### `sqlite:v1_crowd_pauses`

- 產生程式：`app/v1_presence.py`。
- 記錄最近一次評估後暫停推薦的場所，以便在狀態改變時更新路線版本。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `event_id` | TEXT | UUID | 所屬演練事件。 |
| `shelter_id` | TEXT | — | 暫停推薦的名冊場所 ID。 |

### `sqlite:v1_drill_events`

- 用途：新版 API 的演練事件。
- 產生程式：app/v1_navigation.py。
- 輸入：演練 CLI 的標題、時段及名冊與路網版本。
- 更新：由應用程式寫入，透過版本控制、交易或清理指令更新。
- 限制：現行後端以演練與真實事件為範圍。時段不得重疊。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `event_id` | TEXT | — | 演練事件 ID。 |
| `title` | TEXT | — | 演練標題。 |
| `starts_at` | REAL | Unix 秒 | 演練開始時間。 |
| `ends_at` | REAL | Unix 秒 | 事件排定或實際結束時間。未結束的真實事件使用資料庫上限值，API 以 null 回傳。 |
| `created_at` | REAL | Unix 秒 | 建立時間。 |
| `graph_version` | TEXT | — | 演練固定的路網 OSM 快照時間。 |
| `catalog_version` | TEXT | — | 演練固定的名冊版本。 |
| `routing_revision` | INTEGER | — | 路線資料版本。 |
| `mode` | TEXT | — | 演練或真實模式。 |
| `earthquake_id` | TEXT/null | UUID | 真實事件所參照的已同步報告。 |
| `ended_at` | REAL/null | Unix 秒 | 管理員手動結束事件的時間。 |

### `sqlite:v1_drill_shelters`

- 用途：演練選入的場所。
- 產生程式：app/v1_navigation.py。
- 輸入：演練 CLI 篩選出的場所及事件。
- 更新：由應用程式寫入，透過版本控制、交易或清理指令更新。
- 限制：儲存名冊 ID 與事件關聯，開設及入口查核須由其他資料提供。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `event_id` | TEXT | — | 所屬演練事件 ID。 |
| `shelter_id` | TEXT | — | 選入的公開名冊場所 ID。 |

### `sqlite:v1_retired_refresh`

- 用途：輪換過的 refresh token 摘要。
- 產生程式：app/v1_auth.py。
- 輸入：成功的刷新交易，以及舊欄位的遷移。
- 更新：由應用程式寫入，透過版本控制、交易或清理指令更新。
- 限制：重用已輪換摘要會撤銷工作階段。隨工作階段清理。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `refresh_hash` | TEXT | — | 已輪換的 refresh token SHA-256。 |
| `session_id` | TEXT | — | 原工作階段 ID。 |
| `retired_at` | REAL | Unix 秒 | 輪換或遷移時間。 |

### `sqlite:v1_road_reports`

- 產生程式：`app/v1_road.py`。
- 保存演練路況及審核紀錄。以事件與路段統計確認後仍有效的回報。GPS 樣本只供當次驗證。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `report_id` | TEXT | UUID | 回報主鍵。 |
| `event_id` | TEXT | UUID | 所屬演練事件。 |
| `user_id` | TEXT | UUID | 回報帳號。 |
| `graph_version` | TEXT | — | 回報使用的演練路網版本。 |
| `edge_id` | TEXT | — | 該版本的 OSM 路段 ID。 |
| `kind` | TEXT | — | `closure` 封閉或 `congestion` 擁擠。 |
| `congestion_level` | INTEGER／NULL | 級 | 擁擠等級，封閉回報為空值。 |
| `status` | TEXT | — | 待審核、已確認、已駁回、已解除或已逾期。 |
| `observed_at` | REAL | epoch 秒 | 使用者觀測時間。 |
| `created_at` | REAL | epoch 秒 | 伺服器收件時間。 |
| `confirmed_at` | REAL／NULL | epoch 秒 | 管理員確認時間。 |
| `expires_at` | REAL／NULL | epoch 秒 | 已確認擁擠的到期時間。 |
| `version` | INTEGER | — | 審核與逾期更新的版本號。 |
| `note` | TEXT／NULL | — | 使用者附註，演練結束滿 24 小時後由 prune 清除。 |
| `review_reason` | TEXT／NULL | — | 最近一次人工審核的理由。 |
| `reviewed_by` | TEXT／NULL | UUID | 最近一次人工審核的管理員帳號。 |
| `reviewed_at` | REAL／NULL | epoch 秒 | 最近一次人工審核的時間。 |

### `sqlite:v1_routes`

- 用途：本人的步行路線與保存期限。
- 產生程式：app/v1_navigation.py。
- 輸入：以事件固定快照及使用者當次起點計算的路線。
- 更新：由應用程式寫入，透過版本控制、交易或清理指令更新。
- 限制：原始定位不保存。演練結束滿 24 小時後由 prune 移除幾何詳情及相關重送紀錄。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `route_id` | TEXT | — | 路線 ID。 |
| `event_id` | TEXT | — | 所屬演練事件 ID。 |
| `user_id` | TEXT | — | 路線所屬帳號。 |
| `shelter_id` | TEXT | — | 目的地名冊 ID。 |
| `status` | TEXT | — | 路線狀態，例如 active、superseded。 |
| `created_at` | REAL | Unix 秒 | 建立時間。 |
| `valid_until` | REAL | Unix 秒 | 路線有效期限。 |
| `payload` | TEXT | — | 吸附到步行路網的幾何、步驟及 API 路線資料的 JSON 文字，清除後為空。 |
| `reroute_reason` | TEXT／NULL | — | 路線首次被標為需要改道的原因。 |
| `check_in_id` | TEXT／NULL | UUID | 此路線關聯的報到紀錄。 |

### `sqlite:v1_sessions`

- 用途：裝置綁定的登入工作階段。
- 產生程式：app/v1_auth.py。
- 輸入：有效登入、更新及登出操作。
- 更新：由應用程式寫入，透過版本控制、交易或清理指令更新。
- 限制：以雜湊保存安行 token，並保留撤銷理由。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `session_id` | TEXT | — | 工作階段 ID。 |
| `user_id` | TEXT | — | 所屬安行帳號。 |
| `device_id` | TEXT | — | 客戶端安裝識別碼。 |
| `access_hash` | TEXT | — | 目前 access token 的 SHA-256。 |
| `access_expires_at` | REAL | Unix 秒 | 目前 access token 到期時間。 |
| `refresh_hash` | TEXT | — | 目前 refresh token 的 SHA-256。 |
| `previous_refresh_hash` | TEXT | — | 舊版資料的前一枚刷新摘要，建表遷移後清為空。 |
| `expires_at` | REAL | Unix 秒 | 工作階段與刷新憑證的最終期限。 |
| `created_at` | REAL | Unix 秒 | 建立時間。 |
| `revoked_at` | REAL | Unix 秒 | 撤銷時間，有效工作階段為空。 |
| `revoked_reason` | TEXT | — | 撤銷原因。 |

### `sqlite:v1_users`

- 用途：Google 登入對應的帳號及權限狀態。
- 產生程式：app/v1_auth.py。
- 輸入：Google ID token 驗證後的 sub、角色及狀態更新。
- 更新：由應用程式寫入，透過版本控制、交易或清理指令更新。
- 限制：不保存 Google token。角色為 member 或 admin。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `user_id` | TEXT | — | 安行帳號 ID。 |
| `google_sub` | TEXT | — | Google 驗證後的主體識別碼。 |
| `role` | TEXT | — | 成員或管理員。 |
| `status` | TEXT | — | 有效或停用。 |
| `version` | INTEGER | — | 帳號修改版本，用於避免覆蓋並行更新。 |
| `created_at` | REAL | Unix 秒 | 建立時間。 |
| `last_login_at` | REAL | Unix 秒 | 最近登入時間，尚無登入時為空。 |

## 舊版合成演練（`/api/`）

`data/demo.json` 可直接驗證與作為正規化格式範本；以下欄位以 ``app/datasets.py`` 的 Pydantic 模型為準。內部 API 資料型態見 `/docs`、`/openapi.json`。

### 標準路網資料

| 群組 | 欄位 | 說明 |
|---|---|---|
| dataset | version / source / drill / crs | 來源版本、說明、必須 true 的演練標記、必須 EPSG:4326 |
| nodes | id / name / lat / lon | 唯一入口或路口代碼、名稱、WGS84；原型限制臺北附近座標 |
| edges | id / a / b / length | 唯一路段代碼、兩端節點、沿路網長度 m；目前為雙向可步行路段 |
| edges | stairs / slope / width / surface_ok / risk | 樓梯、坡度 %、有效寬度 m、鋪面確認、0–1情境風險 |
| shelters | id / name / node_id / disaster | 唯一場所、名稱、實際查核入口節點、earthquake／airraid／other |
| shelters | status | open / closed / unknown；不是名冊存在就視為開設 |
| shelters | capacity / accessible_capacity | 人數上限與已查核適用容量；未知用 null，不能自行估計輪椅名額 |
| shelters | entrance_step_free / space_accessible / accessible_toilet | true / false / null；需要無障礙時 null 不視為符合 |
| shelters | background / background_accessible | 已知情境非 App 背景總人數及其中需無障礙人數；不可與 App 到達重複相加 |
| shelters | source / version | 各場所的來源與查核版本 |
| areas | id / name / node_id | 人口區域代碼、名稱、演練需求起點；不可僅依可能重複的里名串接 |
| areas | population / elderly / area_km2 | 同期人口、65歲以上人口、以正確投影求得的面積 km² |
| areas | stat_period / boundary_version / bounds | YYYY-MM 或 synthetic、界線版本、WGS84 [西,南,東,北]；目前圖形是合成區塊示意 |

來源格式不一致時先正規化，保留未匹配紀錄與原始檔，不猜測欄位。已知完整里界多邊形與道路曲線的正式 GIS 匯入還需擴充；目前模型使用節點、雙向邊及示意區塊，不能稱為全市 PostGIS 完成品。

### 導航與容量

使用者年齡、需求、同意及版本在 `users`／`profile_history`；訪客沒有個人需求持久化。憑證雜湊與期限在 `sessions`。

`allocations` 保存 owner session、唯一 request_id、請求內容雜湊、目的地、整組人數、需無障礙人數、需求版本、資料版本、路徑與狀態。一般配置不能超過「總容量－保留無障礙容量」；需無障礙名額另外限制。全組路線都採最嚴格必要條件。

狀態：`proposed → accepted → arrived → left`；在途可 `cancelled`、`expired` 或 `invalidated`。已到達的人直到離開才停止計數。相同 request_id、相同內容回傳原紀錄；改內容回409。重新規劃在同一交易排除舊配置計算新負載，失敗會 rollback。

硬限制通過後，候選成本 `0.55 × (分鐘 / 30) + 0.20 × 風險 + 0.25 × 預估負載比`；最短路徑使用路網距離，並且限制相對可行最短時間的額外步行上限。權重版本 `group-greedy-v1`；這些是待校準設計參數，不是官方安全標準。此版本不是最小成本流／整數規劃的全域最適解。

### 回報與照片

`reports` 指向 edge 或 shelter、紀錄種類、發現時間、說明與狀態。高嚴重度先 `avoiding`；低嚴重度 `pending`；管理者以 `confirmed`／`resolved` 更新。審核歷史在 `report_audit`。多筆回報不自動當成真實；有任一仍避開／封閉的回報即排除對象。封閉不因逾時解除。

`photos` 存重新編碼 JPEG，不保留原始檔名與 EXIF。讀取需要本人 bearer 或管理金鑰。HTTP API 不提供匿名照片 URL。照片與自由文字保存30天需排程執行清理。

### 實驗結果

`experiments` 保存參數、種子、資料與演算法版本、每種子每策略結果及摘要。JSON 完整結果含障礙真值與觀測回報，CSV 輸出純量指標。

需求＝round(人口×日間情境倍率×避難比例)。隨機家庭1–4人，含無障礙成員者有1人使用無障礙適用容量，全組不拆分。App使用／接受率以乘積決定採用建議者；非使用者先依 A 分配，避免將同一人重複計入。

所有策略的平均／P95都有各自成功者資料；公平時間比較另取三策略皆成功的相同家庭，依人數加權。摘要的 min–max 只是多種子結果範圍，不是統計信賴區間。全體無人共同安置時時間指標為 null，不填0。

危險暴露計算路徑穿越模擬真實障礙的人數，每人最多一次；約束違反只計 C 實際管理並推薦的路線，不把非使用者自行走過阻斷路段算成推薦錯誤。無障礙成功率分母為含無障礙成員的整組人數，非僅輪椅成員數；欄位名稱明確保留 group。

### 保存期限

`prune` 清理30天前已結束的導航、舊需求版本、照片與回報自由文字；清理 rate limit。確認封閉狀態、審核理由與聚合實驗保留供查核；任何紀錄內都不應寫入與導航無關的病名、診斷、身分證或聯絡地址。已到達人數及其必要持有紀錄不會被任意清空。

### `sqlite:v1_user_notification_settings`

以使用者 ID 對應帳號的通知偏好與已驗證 Email，管理員帳號 API 不公開地址。

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `user_id` | TEXT | UUID | 使用者 ID，主鍵。 |
| `email` | TEXT/null | — | Google 已驗證的地址。 |
| `email_verified` | INTEGER | 布林 | 本次登入是否提供已驗證地址。 |
| `email_updated_at` | REAL/null | Unix 秒 | 上次更新驗證結果的時間。 |
| `email_earthquake` | INTEGER | 布林 | 地震報告 Email 偏好，預設關閉。 |
| `email_route_changed` | INTEGER | 布林 | 改道 Email 偏好，預設關閉。 |

### `sqlite:v1_notifications`

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `notification_id` | TEXT | UUID | 收件匣通知 ID，主鍵。 |
| `user_id` | TEXT | UUID | 收件帳號。 |
| `type` | TEXT | — | 通知類型。 |
| `event_id` | TEXT/null | UUID | 相關事件 ID。 |
| `payload` | TEXT | JSON | `NotificationData`。 |
| `dedupe_key` | TEXT | JSON | 特定通知類型的業務資源識別欄位。 |
| `created_at` | REAL | Unix 秒 | 寫入時間。 |
| `read_at` | REAL/null | Unix 秒 | 第一次標成已讀的時間。 |
| `expires_at` | REAL/null | Unix 秒 | 通知相關行動的期限。 |

### `sqlite:v1_email_outbox`

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `notification_id` | TEXT | UUID | 對應收件匣通知，主鍵。 |
| `user_id` | TEXT | UUID | 收件帳號。 |
| `type` | TEXT | — | 地震報告或改道。 |
| `status` | TEXT | — | 等待、送出、失敗或取消。 |
| `attempts` | INTEGER | 次 | 已領取的發送嘗試次數。 |
| `next_attempt_at` | REAL | Unix 秒 | 最早可再次領取的時間。 |
| `deadline_at` | REAL/null | Unix 秒 | 發送期限。 |
| `sent_at` | REAL/null | Unix 秒 | SMTP 確認收件的時間。 |
| `last_error` | TEXT/null | — | 固定錯誤代碼。 |

### `sqlite:v1_earthquakes`

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `earthquake_id` | TEXT | UUID | 地震報告的穩定 ID。 |
| `occurred_at` | REAL | Unix 秒 | 發震時間。 |
| `latitude` | REAL | 度 | 震央緯度。 |
| `longitude` | REAL | 度 | 震央經度。 |
| `source_url` | TEXT/null | — | 本版報告的官方明細網址。 |
| `taipei` | INTEGER | 布林 | 臺北市是否有大於零的震度。 |
| `digest` | TEXT | SHA-256 | 正規化報告內容摘要。 |
| `latest_issue_at` | REAL/null | Unix 秒 | 已辨識的最新發布時間，用以判斷報告修訂。 |
| `version` | INTEGER | 版 | 採用的報告內容版本。 |
| `payload` | TEXT | JSON | 地震報告 API 回應。 |

### `sqlite:v1_earthquake_sources`

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `dataset` | TEXT | — | 氣象署資料集代碼。 |
| `source_key` | TEXT | — | 來源內報告編號、網址或精確發震位置時間鍵。 |
| `source_url` | TEXT/null | — | 來源官方報告明細網址。 |
| `earthquake_id` | TEXT | UUID | 對應的穩定報告 ID。 |

### `sqlite:v1_earthquake_sync`

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `source` | TEXT | — | 資料集或完整同步狀態鍵。 |
| `lease_id` | TEXT/null | UUID | 本次來源同步工作的識別碼。 |
| `lease_until` | REAL | Unix 秒 | 同步工作允許獨占的期限。 |
| `next_attempt_at` | REAL | Unix 秒 | 下次可同步的時間。 |
| `failures` | INTEGER | 次 | 連續上游失敗次數。 |
| `advanced` | INTEGER | 布林 | 來源自上次完整同步後是否成功。 |
| `last_complete_sync_at` | REAL/null | Unix 秒 | 最近兩來源完整同步時間。 |

### `sqlite:v1_event_audit`

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `change_id` | INTEGER | — | 異動主鍵。 |
| `event_id` | TEXT | UUID | 異動事件。 |
| `operator_id` | TEXT | UUID | 管理員帳號。 |
| `action` | TEXT | — | 開始或結束。 |
| `reason` | TEXT | — | 管理員提供的理由。 |
| `changed_at` | REAL | Unix 秒 | 異動時間。 |

### `sqlite:v1_shelter_opening_audit`

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `event_id` | TEXT | UUID | 有效事件。 |
| `shelter_id` | TEXT | — | 室內收容處所 ID。 |
| `version` | INTEGER | 版 | 此事件及場所的遞增版本。 |
| `status` | TEXT | — | 開設、關閉、未確認。 |
| `basis_source` | TEXT/null | — | 官方公告來源。 |
| `basis_url` | TEXT/null | — | 公告網址。 |
| `basis_published_at` | REAL/null | Unix 秒 | 公告發布時間。 |
| `set_at` | REAL | Unix 秒 | 管理員設定時間。 |
| `operator_id` | TEXT | UUID | 管理員帳號。 |
| `reason` | TEXT | — | 管理員提供的理由。 |

### `sqlite:v1_event_announcements`

#### `SQLite`

| 欄位 | 型別 | 單位 | 說明 |
|---|---|---|---|
| `announcement_id` | TEXT | UUID | 公告主鍵。 |
| `event_id` | TEXT | UUID | 所屬事件。 |
| `operator_id` | TEXT | UUID | 發布者帳號。 |
| `title` | TEXT | — | 公告標題。 |
| `body` | TEXT | — | 公告內容。 |
| `published_at` | REAL | Unix 秒 | 發布時間。 |
