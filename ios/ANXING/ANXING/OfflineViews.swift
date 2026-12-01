import ANXINGKit
import SwiftUI

struct OfflineHomeSections: View {
    @Environment(\.locale) private var locale
    let model: AppModel

    var body: some View {
        if model.showsOfflineHome {
            Section {
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    ThemeBanner(tone: .notice, systemImage: "wifi.slash") {
                        Text("離線模式").font(.headline).foregroundStyle(.primary)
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
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                            Text("這支手機最後下載：\(downloaded)")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        } else {
                            Text("此手機尚無離線資料包。")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                    }
                    if !model.isSignedIn || model.offline.needsSignIn {
                        Button("重新登入") { Task { await model.signIn() } }
                            .buttonStyle(.borderedProminent)
                            .frame(minHeight: Theme.minTouchTarget)
                            .disabled(
                                !model.canSignIn || !model.offline.networkAvailable || model.isManagingSession
                            )
                    }
                }
                .padding(.vertical, Theme.Spacing.xs)
            }
        }
        Section {
            if model.showsOfflineHome, let route = model.offline.latestRoute {
                NavigationLink {
                    RouteReferenceView(route: route, offline: true)
                } label: { Label("最近路線", systemImage: "map") }
            }
            NavigationLink {
                OfflineCardList(model: model)
            } label: {
                Label("避難卡", systemImage: "person.text.rectangle")
            }
            NavigationLink {
                OfflineRegistry(model: model.offline)
            } label: {
                Label("場所名冊", systemImage: "building.2")
            }
            NavigationLink {
                OfflineGuidanceView(model: model.offline)
            } label: {
                Label("指引與緊急電話", systemImage: "phone.fill")
            }
            if model.offline.bundleRefreshFailed {
                ThemeBanner(tone: .notice, systemImage: "exclamationmark.triangle") {
                    (model.offline.bundle == nil ? Text("無法更新離線資料。")
                        : Text("無法更新離線資料，暫用這支手機上的版本。"))
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
        } header: {
            ThemeSectionHeader(title: "離線功能", systemImage: "tray.full", tone: .accent)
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
                    ThemeBanner(tone: .unknown, systemImage: "info.circle") {
                        Text(verbatim: notice).font(.footnote).foregroundStyle(.secondary)
                    }
                }
                Picker("場所類型", selection: $filter) {
                    Text("全部").tag(Filter.all)
                    Text("室外空曠處").tag(Filter.refuge)
                    Text("收容處所").tag(Filter.shelter)
                }
                let results = groups
                if results.isEmpty {
                    Text("沒有符合條件的場所。")
                        .foregroundStyle(.secondary)
                }
                ForEach(results, id: \.district) { group in
                    Section {
                        ForEach(group.places, id: \.shelterID) { place in
                            NavigationLink {
                                OfflinePlaceDetail(place: place)
                            } label: {
                                HStack(alignment: .top, spacing: Theme.Spacing.md) {
                                    Image(systemName: place.kind.registrySymbol)
                                        .font(.headline)
                                        .foregroundStyle(place.kind.registryTone.foreground)
                                        .frame(minWidth: 24)
                                        .padding(.top, 2)
                                        .accessibilityHidden(true)
                                    VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                                        Text(verbatim: place.name).font(.headline)
                                        Text(place.kind.registryLabel)
                                            .font(.subheadline)
                                            .foregroundStyle(.secondary)
                                    }
                                }
                                .padding(.vertical, Theme.Spacing.xs)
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
                    .foregroundStyle(.secondary)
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
            Section {
                LabeledContent("行政區", value: place.district)
                LabeledContent("場所類型") {
                    ThemeStatusChip(
                        text: place.kind.registryLabel,
                        systemImage: place.kind.registrySymbol,
                        tone: place.kind.registryTone
                    )
                }
                LabeledContent("地址", value: place.address ?? String(localized: "未提供"))
                LabeledContent(
                    "名冊容量",
                    value: place.capacity?.formatted(.number.locale(locale)) ?? String(localized: "未提供")
                )
                let verified = place.entrance?.verification == .known(.fieldVerified)
                LabeledContent("入口") {
                    ThemeStatusChip(
                        text: verified ? String(localized: "入口已查核") : String(localized: "入口未查核"),
                        systemImage: verified ? "checkmark.circle" : "questionmark.circle",
                        tone: verified ? .accent : .unknown
                    )
                }
            }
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

    var registrySymbol: String {
        switch self {
        case .known(.refuge): "tree"
        case .known(.shelter): "building.2"
        case .unknown: "mappin"
        }
    }

    var registryTone: Theme.Tone {
        switch self {
        case .known(.refuge): .openSpace
        case .known(.shelter): .shelter
        case .unknown: .unknown
        }
    }
}

struct OfflineGuidanceView: View {
    let model: OfflineModel

    var body: some View {
        let guidance = OfflineGuidance(bundle: model.bundle)
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                TranslationDraftNotice()
                OfflineGuidanceContent(guidance: guidance, notices: guidance.notices, interactive: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Theme.Spacing.lg)
        }
        .background(Color(uiColor: .systemGroupedBackground))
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

    private var primaryText: Color { interactive ? .primary : .black }
    private var secondaryText: Color { interactive ? .secondary : Color.black.opacity(0.8) }

    var body: some View {
        let paragraphs = guidance.paragraphs
        VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                sectionHeading("地震避難指引", systemImage: "shield.lefthalf.filled", tone: .accent)
                ForEach(paragraphs.indices, id: \.self) { index in
                    Text(verbatim: paragraphs[index])
                        .font(.body)
                        .foregroundStyle(primaryText)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .modifier(GuidanceBlockSurface(interactive: interactive))

            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                sectionHeading("緊急電話", systemImage: "phone.fill", tone: .danger)
                ForEach(guidance.contacts) { contact in
                    contactLine(contact)
                }
            }

            if !notices.isEmpty {
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    sectionHeading("注意事項", systemImage: "info.circle", tone: .unknown)
                    ForEach(notices.indices, id: \.self) { index in
                        HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                            Text(verbatim: "•")
                                .foregroundStyle(secondaryText)
                                .accessibilityHidden(true)
                            Text(verbatim: notices[index])
                                .font(.subheadline)
                                .foregroundStyle(primaryText)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .modifier(GuidanceBlockSurface(interactive: interactive))
            }

            Text(verbatim: guidance.attribution)
                .font(.footnote)
                .foregroundStyle(secondaryText)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func sectionHeading(
        _ title: LocalizedStringKey, systemImage: String, tone: Theme.Tone
    ) -> some View {
        HStack(spacing: Theme.Spacing.sm) {
            Image(systemName: systemImage)
                .font(.headline)
                .foregroundStyle(interactive ? tone.foreground : .black)
                .accessibilityHidden(true)
            Text(title)
                .font(.headline)
                .foregroundStyle(primaryText)
        }
        .accessibilityAddTraits(.isHeader)
    }

    @ViewBuilder private func contactLine(_ contact: OfflineGuidance.Contact) -> some View {
        let row = HStack(spacing: Theme.Spacing.md) {
            Image(systemName: "phone.fill")
                .font(.headline)
                .foregroundStyle(interactive ? Theme.danger : .black)
                .accessibilityHidden(true)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: Theme.Spacing.sm) {
                    Text(verbatim: contact.number)
                        .font(.title2.bold().monospacedDigit())
                        .foregroundStyle(interactive ? Theme.danger : .black)
                    Text(verbatim: contact.label)
                        .font(.headline)
                        .foregroundStyle(primaryText)
                    Spacer(minLength: 0)
                }
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    Text(verbatim: contact.number)
                        .font(.title2.bold().monospacedDigit())
                        .foregroundStyle(interactive ? Theme.danger : .black)
                    Text(verbatim: contact.label)
                        .font(.headline)
                        .foregroundStyle(primaryText)
                }
            }
        }
        .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget, alignment: .leading)
        .padding(.horizontal, Theme.Spacing.md)
        .padding(.vertical, Theme.Spacing.sm)
        .background(
            interactive ? Theme.Tone.danger.fill : Color.white,
            in: RoundedRectangle(cornerRadius: Theme.Radius.md, style: .continuous)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.md, style: .continuous)
                .strokeBorder(interactive ? Theme.Tone.danger.border : Color.black, lineWidth: interactive ? 1 : 1.5)
        )

        if interactive, let url = URL(string: "tel:\(contact.number)") {
            Link(destination: url) { row }
                .accessibilityLabel(Text(verbatim: contact.line))
                .accessibilityHint("撥打緊急電話")
        } else {
            row
                .accessibilityElement(children: .combine)
                .accessibilityLabel(Text(verbatim: contact.line))
        }
    }
}

private struct GuidanceBlockSurface: ViewModifier {
    let interactive: Bool

    func body(content: Content) -> some View {
        if interactive {
            content.themeCard()
        } else {
            content
                .padding(Theme.Spacing.md)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.white)
                .overlay(
                    RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
                        .strokeBorder(Color.black.opacity(0.35), lineWidth: 1)
                )
        }
    }
}

func offlineDate(_ date: Date, locale: Locale) -> String {
    date.formatted(Date.FormatStyle(
        date: .abbreviated, time: .shortened, locale: locale,
        timeZone: TimeZone(identifier: "Asia/Taipei")!
    ))
}
