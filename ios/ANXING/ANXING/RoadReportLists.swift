import ANXINGKit
import MapKit
import Observation
import SwiftUI

@MainActor
@Observable
final class RoadSegmentCache {
    private struct Key: Hashable {
        let graphVersion: String
        let edgeID: String

        init(_ report: RoadReport) {
            graphVersion = report.graphVersion
            edgeID = report.edgeID
        }
    }

    private struct Lookup: Hashable {
        let segment: Key
        let eventID: UUID
    }

    private var segments: [Key: RoadSegmentDetail] = [:]
    @ObservationIgnored private var pending: [Lookup: Task<RoadSegmentDetail, Error>] = [:]

    func segment(for report: RoadReport) -> RoadSegmentDetail? {
        segments[Key(report)]
    }

    func load(
        _ report: RoadReport, using client: APIClient, activeEvent: Event? = nil
    ) async throws -> RoadSegmentDetail {
        let key = Key(report)
        if let segment = segments[key] { return segment }
        // 同一路段的圖資可跨事件沿用，但查詢結果仍受事件是否有效影響。
        let eventID = activeEvent.flatMap { event in
            event.graphVersion == report.graphVersion ? event.eventID : nil
        } ?? report.eventID
        let lookup = Lookup(segment: key, eventID: eventID)
        if let task = pending[lookup] { return try await task.value }
        let task = Task {
            try await client.roadSegment(
                edgeID: report.edgeID, eventID: eventID, graphVersion: report.graphVersion
            )
        }
        pending[lookup] = task
        defer { pending[lookup] = nil }
        let segment = try await task.value
        segments[key] = segment
        return segment
    }
}

struct MyRoadReportsView: View {
    let client: APIClient
    let offline: OfflineModel
    let segments: RoadSegmentCache
    let activeEvent: Event?

    @State private var reports: [RoadReport] = []
    @State private var failure: DisplayError?
    @State private var isLoading = true
    @State private var loadID = UUID()

    var body: some View {
        List {
            TranslationDraftNotice()
            if isLoading && reports.isEmpty {
                ProgressView("正在載入回報")
            } else if let failure {
                ErrorMessageView(failure: failure)
            } else if reports.isEmpty {
                Text("這支手機還沒有路況回報。")
            }
            ForEach(reports) { report in
                RoadReportSummary(report: report, segmentName: segments.segment(for: report)?.name)
                    .task(id: loadID) {
                        _ = try? await segments.load(report, using: client, activeEvent: activeEvent)
                    }
            }
        }
        .navigationTitle("我的回報")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .refreshable { await load() }
    }

    private func load() async {
        let identity = offline.identity
        let requestID = UUID()
        loadID = requestID
        isLoading = true
        failure = nil
        defer { if loadID == requestID { isLoading = false } }
        do {
            let ids = try await offline.roadReportIDs()
            var latest: [RoadReport] = []
            for id in ids {
                try Task.checkCancellation()
                do {
                    latest.append(try await client.roadReport(id))
                } catch let error as APIError where error.statusCode == 404 {
                    // 伺服器已沒有這筆本人回報，繼續查詢其他回報。
                }
            }
            guard loadID == requestID, !Task.isCancelled, offline.identity == identity else { return }
            reports = latest
        } catch {
            guard loadID == requestID, !Task.isCancelled, offline.identity == identity else { return }
            failure = DisplayError(error)
        }
    }
}

struct AdminRoadReportsView: View {
    let client: APIClient
    let eventID: UUID
    let segments: RoadSegmentCache

    @State private var filter = RoadReportStatus.pending
    @State private var items: [AdminRoadReport] = []
    @State private var nextCursor: String?
    @State private var loading = false
    @State private var loadID = UUID()
    @State private var reviewing = false
    @State private var selectedReport: AdminRoadReport?
    @State private var review: Review?
    @State private var failure: DisplayError?
    @State private var reviewFailure: DisplayError?
    @State private var reloadMessage: String?

    private struct Review: Identifiable {
        let item: AdminRoadReport
        let action: RoadReviewInput.Action

        var id: UUID { item.id }
    }

    var body: some View {
        List {
            statusFilter
            TranslationDraftNotice()
            if let reloadMessage {
                ThemeBanner(tone: .notice, systemImage: "arrow.clockwise") {
                    Text(reloadMessage).font(.subheadline)
                }
            }
            if let failure { ErrorMessageView(failure: failure) }
            if loading {
                ProgressView("正在載入回報")
            } else if failure == nil && items.isEmpty {
                Text("沒有符合狀態的回報。")
                    .foregroundStyle(.secondary)
            }
            ForEach(items) { item in
                Button {
                    selectedReport = item
                } label: {
                    HStack {
                        RoadReportSummary(
                            report: item.report, segmentName: segments.segment(for: item.report)?.name
                        )
                        Spacer()
                        Image(systemName: "chevron.right")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.secondary)
                            .accessibilityHidden(true)
                    }
                    .padding(.vertical, 4)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .task { _ = try? await segments.load(item.report, using: client) }
            }
            if nextCursor != nil {
                Button("載入更多") { Task { await load(reset: false) } }
                    .disabled(loading || reviewing)
            }
        }
        .navigationTitle("審核路況")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: filter) {
            reloadMessage = nil
            await load(reset: true)
        }
        .refreshable {
            reloadMessage = nil
            await load(reset: true)
        }
        .sheet(item: $selectedReport, onDismiss: { review = nil }) { item in
            NavigationStack {
                List {
                    RoadReportMap(report: item.report, client: client, segments: segments)
                    Section {
                        RoadReportSummary(
                            report: item.report, segmentName: segments.segment(for: item.report)?.name
                        )
                        if let note = item.note {
                            LabeledContent("使用者附註", value: note)
                        }
                        if let reason = item.reviewReason {
                            LabeledContent("審核理由", value: reason)
                        }
                        actions(for: item)
                    }
                }
                .navigationTitle("回報位置")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("關閉") { selectedReport = nil }.disabled(reviewing)
                    }
                }
                .sheet(item: $review) { review in
                    ReviewRoadReportSheet(
                        action: review.action, saving: reviewing, failure: reviewFailure
                    ) { reason in
                        reviewing = true
                        Task { await save(review, reason: reason) }
                    }
                    .interactiveDismissDisabled(reviewing)
                }
            }
            .interactiveDismissDisabled(reviewing)
        }
    }

    private var statusFilter: some View {
        ScrollView(.horizontal) {
            HStack(spacing: Theme.Spacing.sm) {
                ForEach(RoadReportStatus.allCases, id: \.self) { status in
                    let isSelected = status == filter
                    Button {
                        filter = status
                    } label: {
                        ThemeStatusChip(
                            text: status.roadLabel,
                            systemImage: isSelected ? "checkmark" : status.roadSymbol,
                            tone: status.roadTone
                        )
                        .fixedSize(horizontal: true, vertical: false)
                        .overlay {
                            if isSelected {
                                RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
                                    .strokeBorder(Theme.accent, lineWidth: 2)
                            }
                        }
                        .frame(minWidth: Theme.minTouchTarget, minHeight: Theme.minTouchTarget)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(isSelected ? .isSelected : [])
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("回報狀態")
        .disabled(reviewing)
    }

    @ViewBuilder
    private func actions(for item: AdminRoadReport) -> some View {
        switch item.report.status {
        case .known(.pending):
            ViewThatFits(in: .horizontal) {
                HStack(spacing: Theme.Spacing.sm) {
                    reviewButton(.confirmed, item: item, prominent: true)
                    reviewButton(.rejected, item: item, prominent: false)
                }
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    reviewButton(.confirmed, item: item, prominent: true)
                    reviewButton(.rejected, item: item, prominent: false)
                }
            }
            .padding(.vertical, Theme.Spacing.xs)
        case .known(.confirmed):
            reviewButton(.resolved, item: item, prominent: false)
                .padding(.vertical, Theme.Spacing.xs)
        default:
            EmptyView()
        }
    }

    @ViewBuilder
    private func reviewButton(
        _ action: RoadReviewInput.Action, item: AdminRoadReport, prominent: Bool
    ) -> some View {
        let button = Button {
            reviewFailure = nil
            review = Review(item: item, action: action)
        } label: {
            Text(action.roadLabel)
                .font(.headline)
                .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
        }
        .disabled(loading || reviewing)

        if prominent {
            button.buttonStyle(.borderedProminent)
        } else {
            button
                .buttonStyle(.bordered)
                .tint(action == .rejected ? Theme.danger : Theme.accent)
        }
    }

    private func load(reset: Bool) async {
        if !reset && (loading || nextCursor == nil) { return }
        let expected = filter
        let cursor = reset ? nil : nextCursor
        let requestID = UUID()
        loadID = requestID
        loading = true
        failure = nil
        if reset {
            items = []
            nextCursor = nil
        }
        defer { if loadID == requestID { loading = false } }
        do {
            let page = try await client.adminRoadReports(eventID: eventID, status: expected, cursor: cursor)
            guard loadID == requestID, filter == expected, !Task.isCancelled else { return }
            items.append(contentsOf: page.items)
            nextCursor = page.nextCursor
        } catch {
            guard loadID == requestID, filter == expected, !Task.isCancelled else { return }
            failure = DisplayError(error)
        }
    }

    private func save(_ review: Review, reason: String) async {
        reviewFailure = nil
        defer { reviewing = false }
        let report = review.item.report
        let input = RoadReviewInput(status: review.action, expectedVersion: report.version, reason: reason)
        do {
            _ = try await client.reviewRoadReport(report.id, input)
            self.review = nil
            selectedReport = nil
            await load(reset: true)
        } catch let error as APIError where ["VERSION_CONFLICT", "INVALID_TRANSITION"].contains(error.code) {
            self.review = nil
            selectedReport = nil
            reloadMessage = String(localized: "回報狀態已變更，正在重新載入。")
            await load(reset: true)
            if failure == nil { reloadMessage = String(localized: "回報狀態已變更，已重新載入。") }
        } catch {
            reviewFailure = DisplayError(error)
        }
    }
}

private struct RoadReportMap: View {
    let report: RoadReport
    let client: APIClient
    let segments: RoadSegmentCache
    @State private var failure: DisplayError?

    var body: some View {
        Section {
            if let segment = segments.segment(for: report) {
                if segment.geometry.type == .known(.lineString),
                   let points = try? segment.geometry.points, points.count >= 2 {
                    map(points)
                } else {
                    Text("路段位置無法顯示")
                }
            } else if let failure {
                ErrorMessageView(failure: failure)
            } else {
                ProgressView("正在載入路段")
            }
        }
        .task {
            do {
                _ = try await segments.load(report, using: client)
            } catch {
                if !Task.isCancelled { failure = DisplayError(error) }
            }
        }
    }

    private func map(_ points: [Coordinates]) -> some View {
        let coordinates = points.map { CLLocationCoordinate2D(latitude: $0.lat, longitude: $0.lon) }
        let polyline = MKPolyline(coordinates: coordinates, count: coordinates.count)
        let padding = 40 * MKMapPointsPerMeterAtLatitude(points[0].lat)
        let region = polyline.boundingMapRect.insetBy(dx: -padding, dy: -padding)
        return VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Map(initialPosition: .rect(region)) {
                MapPolyline(coordinates: coordinates)
                    .stroke(Theme.mapNoticeLine, lineWidth: 7)
            }
            .frame(height: 240)
            .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.md, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.md, style: .continuous)
                    .strokeBorder(Theme.border.opacity(0.6), lineWidth: 1)
            )
            .accessibilityLabel("回報位置")
            Text(verbatim: "© OpenStreetMap contributors · ODbL 1.0")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding(.vertical, Theme.Spacing.xs)
    }
}

private struct RoadReportSummary: View {
    let report: RoadReport
    let segmentName: String?

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .center, spacing: Theme.Spacing.sm) {
                    kindHeader
                    Spacer(minLength: Theme.Spacing.sm)
                    statusChip
                }
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    kindHeader
                    statusChip
                }
            }
            if let level = report.congestionLevel {
                Text("擁擠第 \(level) 級")
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(Theme.crowdLevelTone(level).foreground)
            }
            if let segmentName {
                LabeledContent("路段名稱", value: segmentName)
            }
            LabeledContent("路段 ID") {
                Text(report.edgeID)
                    .font(.footnote.monospaced())
                    .foregroundStyle(.secondary)
            }
            LabeledContent("觀測時間", value: report.observedAt.formatted(date: .abbreviated, time: .shortened))
        }
        .font(.subheadline)
        .padding(.vertical, Theme.Spacing.xs)
    }

    private var kindHeader: some View {
        HStack(spacing: Theme.Spacing.xs) {
            Image(systemName: report.kind.roadSymbol)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(report.kind == .known(.closure) ? Theme.danger : Theme.notice)
                .accessibilityHidden(true)
            Text(report.kind.roadLabel)
                .font(.headline)
                .foregroundStyle(.primary)
        }
    }

    private var statusChip: some View {
        ThemeStatusChip(
            text: report.status.roadLabel,
            systemImage: report.status.roadSymbol,
            tone: report.status.roadTone
        )
    }
}

private extension OpenAPIValue where Known == RoadReportKind {
    var roadLabel: String {
        switch self {
        case .known(let kind): kind.roadLabel
        case .unknown: String(localized: "回報類型未確認")
        }
    }

    var roadSymbol: String {
        switch self {
        case .known(let kind): kind.roadSymbol
        case .unknown: "questionmark.circle"
        }
    }
}

private struct ReviewRoadReportSheet: View {
    @Environment(\.dismiss) private var dismiss
    let action: RoadReviewInput.Action
    let saving: Bool
    let failure: DisplayError?
    let submit: (String) -> Void
    @State private var reason = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("審核理由") {
                    Button {
                        reason = action.preset
                    } label: {
                        Label(action.preset, systemImage: "text.badge.checkmark")
                    }
                    TextField("自訂理由", text: $reason, axis: .vertical)
                        .lineLimit(2...4)
                        .onChange(of: reason) { _, value in
                            if value.unicodeScalars.count > 200 {
                                reason = String(value.unicodeScalars.prefix(200))
                            }
                        }
                }
                if let failure {
                    ErrorMessageView(failure: failure)
                }
            }
            .disabled(saving)
            .navigationTitle(action.roadLabel)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }.disabled(saving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("送出審核") { submit(trimmedReason) }
                        .disabled(saving || trimmedReason.isEmpty)
                }
            }
        }
    }

    private var trimmedReason: String { reason.trimmingCharacters(in: .whitespacesAndNewlines) }
}

private extension RoadReviewInput.Action {
    var roadLabel: String {
        switch self {
        case .confirmed: String(localized: "確認")
        case .rejected: String(localized: "駁回")
        case .resolved: String(localized: "解除")
        }
    }

    var preset: String {
        switch self {
        case .confirmed: String(localized: "演練查核完成")
        case .rejected: String(localized: "查無此狀況")
        case .resolved: String(localized: "已排除")
        }
    }
}
