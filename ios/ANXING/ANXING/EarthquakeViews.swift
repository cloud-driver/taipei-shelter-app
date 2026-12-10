import ANXINGKit
import SwiftUI

struct EarthquakeListView: View {
    let client: APIClient
    @State private var taipeiOnly = true
    @State private var items: [Earthquake] = []
    @State private var nextCursor: String?
    @State private var lastSync: Date?
    @State private var stale = false
    @State private var loaded = false
    @State private var isLoading = false
    @State private var failure: DisplayError?
    @State private var requestID = UUID()

    var body: some View {
        List {
            Toggle("只顯示臺北市有感地震", isOn: $taipeiOnly)
            if let lastSync {
                Section {
                    LabeledContent("最近完整同步") { Text(lastSync, format: .dateTime) }
                    if stale {
                        ThemeBanner(tone: .notice, systemImage: "clock.badge.exclamationmark") {
                            Text("氣象署資料同步延遲")
                        }
                    }
                }
            }
            if let failure { ErrorMessageView(failure: failure) }
            ForEach(items) { quake in
                NavigationLink {
                    EarthquakeDetailView(earthquake: quake, stale: stale)
                } label: {
                    VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                        Text(quake.locationText ?? String(localized: "震央位置未提供")).font(.headline)
                        Text(quake.occurredAt, format: .dateTime.month().day().hour().minute())
                            .font(.subheadline).foregroundStyle(.secondary)
                        Text("規模 \(quake.magnitude.formatted(.number))")
                            .font(.subheadline).foregroundStyle(.secondary)
                    }
                    .frame(minHeight: Theme.minTouchTarget)
                }
            }
            if isLoading { ProgressView() }
            if loaded && items.isEmpty { Text("目前沒有符合條件的地震報告").foregroundStyle(.secondary) }
            if nextCursor != nil && !isLoading {
                Button("載入更多") { Task { await load(reset: false) } }
            }
        }
        .navigationTitle("地震報告")
        .task(id: taipeiOnly) { await load(reset: true) }
        .refreshable { await load(reset: true) }
    }

    private func load(reset: Bool) async {
        guard reset || !isLoading else { return }
        let attempt = UUID()
        requestID = attempt
        let showTaipei = taipeiOnly
        isLoading = true
        if reset { loaded = false; items = []; nextCursor = nil }
        defer { if requestID == attempt { isLoading = false } }
        do {
            let page = try await client.earthquakes(taipeiOnly: showTaipei, cursor: nextCursor)
            guard !Task.isCancelled, requestID == attempt, taipeiOnly == showTaipei else { return }
            var ids = Set(items.map(\.id))
            items += page.items.filter { ids.insert($0.id).inserted }
            nextCursor = page.nextCursor
            lastSync = page.lastCompleteSyncAt
            stale = page.syncStatus == .known(.stale)
            loaded = true
            failure = nil
        } catch {
            if !Task.isCancelled, requestID == attempt { failure = DisplayError(error) }
        }
    }
}

struct EarthquakeDetailView: View {
    let earthquake: Earthquake
    var stale = false

    var body: some View {
        List {
            if stale {
                ThemeBanner(tone: .notice, systemImage: "clock.badge.exclamationmark") {
                    Text("氣象署資料同步延遲")
                }
            }
            Section {
                LabeledContent("發震時間") { Text(earthquake.occurredAt, format: .dateTime) }
                LabeledContent("震央", value: earthquake.locationText ?? String(localized: "震央位置未提供"))
                LabeledContent("規模", value: [earthquake.magnitudeType, earthquake.magnitude.formatted(.number)].compactMap { $0 }.joined(separator: " "))
                LabeledContent("深度", value: Measurement(value: earthquake.depthKM, unit: UnitLength.kilometers).formatted(.measurement(width: .abbreviated, usage: .asProvided)))
            }
            Section("各地震度") {
                ForEach(Array(earthquake.intensities.enumerated()), id: \.offset) { _, area in
                    LabeledContent(area.area, value: area.intensity ?? String(localized: "未提供"))
                }
            }
            Section("資料來源") {
                if let url = earthquake.sourceURL {
                    Link("中央氣象署", destination: url)
                } else { Text("中央氣象署") }
            }
        }
        .navigationTitle(earthquake.sourceReportNo?.hasPrefix("DEMO-") == true
            ? Text("【展示】氣象署地震報告") : Text("氣象署地震報告"))
    }
}
