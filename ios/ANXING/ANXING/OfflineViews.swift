import ANXINGKit
import SwiftUI

struct OfflineHomeSections: View {
    @Environment(\.locale) private var locale
    let model: AppModel

    var body: some View {
        if model.showsOfflineHome {
            Section {
                Label {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("離線模式").font(.headline)
                        if let record = model.offline.bundleRecord {
                            let snapshot = record.bundle.generatedAt.formatted(Date.FormatStyle(
                                date: .abbreviated, time: .omitted, locale: locale,
                                timeZone: TimeZone(identifier: "Asia/Taipei")!
                            ))
                            let downloaded = record.confirmedAt?.formatted(Date.FormatStyle(
                                date: .abbreviated, time: .shortened, locale: locale,
                                timeZone: .autoupdatingCurrent
                            )) ?? String(localized: "未提供")
                            Text("名冊資料日期：\(snapshot)")
                            Text("這支手機最後下載：\(downloaded)")
                        } else {
                            Text("此手機尚無離線資料包。")
                        }
                    }
                } icon: {
                    Image(systemName: "wifi.slash")
                }
                if !model.isSignedIn || model.offline.needsSignIn {
                    Button("重新登入") { Task { await model.signIn() } }
                        .disabled(!model.canSignIn || !model.offline.networkAvailable || model.isManagingSession)
                }
            }
        }
        Section {
            NavigationLink("避難卡") { OfflineCardList(model: model) }
            NavigationLink("場所名冊") { OfflineRegistry(model: model.offline) }
            NavigationLink("指引與緊急電話") { OfflineGuidanceView(model: model.offline) }
            if model.offline.bundleRefreshFailed {
                (model.offline.bundle == nil ? Text("無法更新離線資料。")
                    : Text("無法更新離線資料，暫用這支手機上的版本。"))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
    }
}

struct OfflineRegistry: View {
    private enum Filter: Hashable { case all, refuge, shelter }
    private struct DistrictGroup {
        let district: String
        let places: [OfflineBundle.Destination]
    }

    let model: OfflineModel
    @State private var filter = Filter.all
    @State private var search = ""

    private var groups: [DistrictGroup] {
        let search = search.trimmingCharacters(in: .whitespacesAndNewlines)
        let matches = (model.bundle?.destinations ?? []).filter { place in
            let kindMatches = switch filter {
            case .all: true
            case .refuge: place.kind == .known(.refuge)
            case .shelter: place.kind == .known(.shelter)
            }
            return kindMatches && (search.isEmpty || place.name.localizedStandardContains(search))
        }
        let grouped = Dictionary(grouping: matches, by: \.district)
        return grouped.keys.sorted().map { district in
            let places = grouped[district, default: []].sorted {
                $0.name.localizedStandardCompare($1.name) == .orderedAscending
            }
            return DistrictGroup(district: district, places: places)
        }
    }

    var body: some View {
        List {
            TranslationDraftNotice()
            if let bundle = model.bundle {
                if let notice = bundle.notices.first(where: {
                    $0.range(of: #"^[0-9]+ 處名冊場所沒有座標未列入。$"#, options: .regularExpression) != nil
                }) {
                    Text(verbatim: notice).font(.footnote).foregroundStyle(.secondary)
                }
                Picker("場所類型", selection: $filter) {
                    Text("全部").tag(Filter.all)
                    Text("室外空曠處").tag(Filter.refuge)
                    Text("收容處所").tag(Filter.shelter)
                }
                let results = groups
                if results.isEmpty { Text("沒有符合條件的場所。") }
                ForEach(results, id: \.district) { group in
                    Section {
                        ForEach(group.places, id: \.shelterID) { place in
                            NavigationLink {
                                OfflinePlaceDetail(place: place)
                            } label: {
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(verbatim: place.name).font(.headline)
                                    Text(place.kind.registryLabel).foregroundStyle(.secondary)
                                }
                                .accessibilityElement(children: .combine)
                            }
                        }
                    } header: {
                        Text(verbatim: group.district)
                    }
                }
                DisclosureGroup("離線資料包詳細資料") {
                    LabeledContent("資料包版本", value: bundle.bundleVersion)
                }
            } else {
                Text("此手機尚無離線資料包。")
            }
        }
        .searchable(text: $search, prompt: "搜尋場所名稱")
        .navigationTitle("場所名冊")
    }
}

private struct OfflinePlaceDetail: View {
    @Environment(\.locale) private var locale
    let place: OfflineBundle.Destination

    var body: some View {
        List {
            TranslationDraftNotice()
            LabeledContent("行政區", value: place.district)
            LabeledContent("場所類型", value: place.kind.registryLabel)
            LabeledContent("地址", value: place.address ?? String(localized: "未提供"))
            LabeledContent(
                "名冊容量",
                value: place.capacity?.formatted(.number.locale(locale)) ?? String(localized: "未提供")
            )
            LabeledContent(
                "入口",
                value: place.entrance?.verification == .known(.fieldVerified)
                    ? String(localized: "入口已查核") : String(localized: "入口未查核")
            )
        }
        .navigationTitle(place.name)
        .navigationBarTitleDisplayMode(.inline)
    }
}

private extension OpenAPIValue where Known == OfflineBundle.Destination.Kind {
    var registryLabel: String {
        switch self {
        case .known(.refuge): String(localized: "室外空曠處")
        case .known(.shelter): String(localized: "收容處所")
        case .unknown(let value): value
        }
    }
}

struct OfflineGuidanceView: View {
    let model: OfflineModel

    var body: some View {
        let guidance = OfflineGuidance(bundle: model.bundle)
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                TranslationDraftNotice()
                OfflineGuidanceContent(guidance: guidance, notices: guidance.notices, interactive: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding()
        }
        .navigationTitle("指引與緊急電話")
    }
}

enum OfflineCardNotice: String, CaseIterable {
    case walkingEstimate = "walking_estimate"
    case siteCoordinates = "site_coordinates"
    case plannedCapacity = "planned_capacity"

    static var messages: [String] { allCases.map(\.message) }

    private var message: String {
        switch self {
        case .walkingEstimate:
            String(localized: "步行時間依 OpenStreetMap 步行路網估算，不含震後道路受損、擁擠與排隊。")
        case .siteCoordinates:
            String(localized: "場所座標多為場所中心，不是入口；請平時實際走一次確認入口。")
        case .plannedCapacity:
            String(localized: "名冊容量是規劃值，不是即時空位；收容處所開設由區公所決定。")
        }
    }
}

struct OfflineGuidance {
    struct Contact: Identifiable {
        let number: String
        let label: String
        var id: String { number }
        var line: String { "\(label) \(number)" }
    }

    let bundle: OfflineBundle?

    var paragraphs: [String] {
        [
            translated("during_shaking", fallback: bundle?.guidance.duringShaking),
            translated("after_shaking", fallback: bundle?.guidance.afterShaking),
            translated("refuge", fallback: bundle?.guidance.refuge),
            translated("shelter", fallback: bundle?.guidance.shelter),
        ]
    }

    var notices: [String] { bundle?.notices ?? OfflineCardNotice.messages }

    var contacts: [Contact] {
        let contacts = bundle?.contacts.map { Contact(number: $0.number, label: $0.label) } ?? [
            Contact(number: "119", label: String(localized: "消防、救護")),
            Contact(number: "110", label: String(localized: "警察")),
        ]
        return contacts.map { contact in
            let name = switch contact.number {
            case "119": String(localized: "消防、救護")
            case "110": String(localized: "警察")
            default: contact.label
            }
            return Contact(number: contact.number, label: name)
        }
    }

    var attribution: String {
        bundle?.attribution ?? String(localized: "場所：臺北市教育局避難收容處所一覽表、公園處防災公園；路網：© OpenStreetMap contributors，ODbL 1.0")
    }

    private func translated(_ key: String, fallback: String?) -> String {
        if Bundle.main.preferredLocalizations.first == "zh-Hant", let fallback { return fallback }
        return Bundle.main.localizedString(forKey: key, value: fallback, table: nil)
    }
}

struct OfflineGuidanceContent: View {
    let guidance: OfflineGuidance
    let notices: [String]
    let interactive: Bool

    var body: some View {
        let paragraphs = guidance.paragraphs
        VStack(alignment: .leading, spacing: 12) {
            Text("地震避難指引").font(.headline).accessibilityAddTraits(.isHeader)
            ForEach(paragraphs.indices, id: \.self) { index in Text(verbatim: paragraphs[index]) }
            Text("緊急電話").font(.headline).accessibilityAddTraits(.isHeader)
            ForEach(guidance.contacts) { contact in contactLine(contact) }
            if !notices.isEmpty {
                Text("注意事項").font(.headline).accessibilityAddTraits(.isHeader)
                ForEach(notices.indices, id: \.self) { index in Text(verbatim: notices[index]) }
            }
            Text(verbatim: guidance.attribution).font(.footnote).foregroundStyle(.secondary)
        }
    }

    @ViewBuilder private func contactLine(_ contact: OfflineGuidance.Contact) -> some View {
        let line = Text(verbatim: contact.line)
        if interactive, let url = URL(string: "tel:\(contact.number)") {
            Link(destination: url) { line }
                .accessibilityHint("撥打緊急電話")
        } else {
            line
        }
    }
}

func offlineDate(_ date: Date, locale: Locale) -> String {
    date.formatted(Date.FormatStyle(
        date: .abbreviated, time: .shortened, locale: locale,
        timeZone: TimeZone(identifier: "Asia/Taipei")!
    ))
}
