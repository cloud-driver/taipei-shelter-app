import ANXINGKit
import SwiftUI

struct MyRoadReportsView: View {
    let client: APIClient
    let offline: OfflineModel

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
                RoadReportSummary(report: report)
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

    @State private var filter = RoadReportStatus.pending
    @State private var items: [AdminRoadReport] = []
    @State private var nextCursor: String?
    @State private var loading = false
    @State private var loadID = UUID()
    @State private var reviewing = false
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
            TranslationDraftNotice()
            Picker("回報狀態", selection: $filter) {
                ForEach(RoadReportStatus.allCases, id: \.self) { status in
                    Text(status.roadLabel).tag(status)
                }
            }
            .disabled(reviewing)
            if let reloadMessage { Text(reloadMessage).font(.subheadline) }
            if let failure { ErrorMessageView(failure: failure) }
            if loading {
                ProgressView("正在載入回報")
            } else if failure == nil && items.isEmpty {
                Text("沒有符合狀態的回報。")
            }
            ForEach(items) { item in
                VStack(alignment: .leading, spacing: 8) {
                    RoadReportSummary(report: item.report)
                    if let note = item.note {
                        LabeledContent("使用者附註", value: note)
                    }
                    if let reason = item.reviewReason {
                        LabeledContent("審核理由", value: reason)
                    }
                    actions(for: item)
                }
                .padding(.vertical, 4)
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

    @ViewBuilder
    private func actions(for item: AdminRoadReport) -> some View {
        switch item.report.status {
        case .known(.pending):
            HStack {
                reviewButton(.confirmed, item: item)
                reviewButton(.rejected, item: item)
            }
        case .known(.confirmed):
            reviewButton(.resolved, item: item)
        default:
            EmptyView()
        }
    }

    private func reviewButton(_ action: RoadReviewInput.Action, item: AdminRoadReport) -> some View {
        Button(action.roadLabel) {
            reviewFailure = nil
            review = Review(item: item, action: action)
        }
        .buttonStyle(.bordered)
        .disabled(loading || reviewing)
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
            await load(reset: true)
        } catch let error as APIError where ["VERSION_CONFLICT", "INVALID_TRANSITION"].contains(error.code) {
            self.review = nil
            reloadMessage = String(localized: "回報狀態已變更，正在重新載入。")
            await load(reset: true)
            if failure == nil { reloadMessage = String(localized: "回報狀態已變更，已重新載入。") }
        } catch {
            reviewFailure = DisplayError(error)
        }
    }
}

private struct RoadReportSummary: View {
    let report: RoadReport

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            LabeledContent(report.kind.roadLabel, value: report.status.roadLabel)
            if let level = report.congestionLevel {
                Text("擁擠第 \(level) 級")
            }
            LabeledContent("路段 ID", value: report.edgeID)
            LabeledContent("觀測時間", value: report.observedAt.formatted(date: .abbreviated, time: .shortened))
        }
        .font(.subheadline)
    }
}

private extension OpenAPIValue where Known == RoadReportKind {
    var roadLabel: String {
        switch self {
        case .known(let kind): kind.roadLabel
        case .unknown: String(localized: "回報類型未確認")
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
                    Button(action.preset) { reason = action.preset }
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
