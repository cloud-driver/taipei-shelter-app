import ANXINGKit
import Observation
import SwiftUI

@MainActor
@Observable
final class RoadReportDraft {
    private(set) var isOpen = false
    private(set) var isBusy = false
    private(set) var point: Coordinates?
    private(set) var segments: [RoadSegment] = []
    private(set) var selectedEdgeID: String?
    private(set) var report: RoadReport?
    private(set) var failure: DisplayError?

    var kind: RoadReportKind = .closure { didSet { operation = nil } }
    var level = 4 { didSet { operation = nil } }
    var note = "" { didSet { operation = nil } }

    @ObservationIgnored private var action: Task<Void, Never>?
    @ObservationIgnored private var operation: RoadReportOperation?
    private var gpsFix: GPSFix?
    private var observedAt: Date?
    private var graphVersion: String?

    func open() { isOpen = true }

    func close() {
        isOpen = false
        eventChanged()
        failure = nil
        report = nil
        note = ""
        kind = .closure
        level = 4
    }

    func eventChanged() {
        action?.cancel()
        action = nil
        isBusy = false
        resetSelection()
    }

    private func resetSelection() {
        point = nil
        segments = []
        selectedEdgeID = nil
        gpsFix = nil
        observedAt = nil
        graphVersion = nil
        operation = nil
    }

    func select(_ edgeID: String) {
        guard !isBusy else { return }
        selectedEdgeID = edgeID
        operation = nil
        failure = nil
    }

    func find(
        event: Event, client: APIClient, pointSource: @escaping () async throws -> (Coordinates, GPSFix?),
        refreshEvent: @escaping () async -> Void
    ) {
        guard isOpen, !isBusy, report == nil else { return }
        resetSelection()
        begin(refreshEvent: refreshEvent) { [self] in
            let (location, gps) = try await pointSource()
            try Task.checkCancellation()
            point = location
            gpsFix = gps
            observedAt = gps?.observedAt ?? .now
            let match = try await client.nearbyRoadSegments(
                eventID: event.eventID, graphVersion: event.graphVersion, location: location
            )
            try Task.checkCancellation()
            segments = match.items
            graphVersion = match.graphVersion
        }
    }

    func submit(
        event: Event, saving: @escaping (RoadReportOperation) async throws -> RoadReport,
        refreshEvent: @escaping () async -> Void
    ) {
        guard isOpen, !isBusy, report == nil, let edgeID = selectedEdgeID,
              let observedAt, graphVersion == event.graphVersion else { return }
        begin(refreshEvent: refreshEvent) { [self] in
            let operation: RoadReportOperation
            if let previous = self.operation {
                operation = previous
            } else {
                let trimmedNote = note.trimmingCharacters(in: .whitespacesAndNewlines)
                let gps = gpsFix.flatMap { $0.isUsable(policy: event.policy) ? $0 : nil }
                operation = try RoadReportOperation(RoadReportInput(
                    eventID: event.eventID, graphVersion: event.graphVersion,
                    edgeID: edgeID, kind: kind, congestionLevel: kind == .congestion ? level : nil,
                    gpsFix: gps, observedAt: observedAt, note: trimmedNote.isEmpty ? nil : trimmedNote
                ))
                self.operation = operation
            }
            let submitted = try await saving(operation)
            try Task.checkCancellation()
            resetSelection()
            report = submitted
        }
    }

    private func begin(refreshEvent: @escaping () async -> Void, work: @escaping () async throws -> Void) {
        isBusy = true
        failure = nil
        action = Task { [weak self] in
            guard let self else { return }
            defer {
                if !Task.isCancelled {
                    isBusy = false
                    action = nil
                }
            }
            do {
                try await work()
            } catch {
                guard !Task.isCancelled, (error as? APIClientError) != .authenticationChanged else { return }
                failure = DisplayError(error)
                switch (error as? APIError)?.code {
                case "GPS_EDGE_MISMATCH":
                    selectedEdgeID = nil
                    operation = nil
                case "GPS_FIX_INVALID":
                    gpsFix = nil
                    operation = nil
                case "GRAPH_VERSION_MISMATCH", "EVENT_NOT_ACTIVE":
                    resetSelection()
                    await refreshEvent()
                default:
                    break
                }
            }
        }
    }
}

struct RoadReportControls: View {
    @Bindable var draft: RoadReportDraft
    let useGPS: () -> Void
    let submit: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            HStack(spacing: Theme.Spacing.sm) {
                Label {
                    Text("回報路況").font(.headline)
                } icon: {
                    Image(systemName: "exclamationmark.bubble.fill")
                        .foregroundStyle(Theme.notice)
                        .accessibilityHidden(true)
                }
                Spacer()
                Button("關閉") { draft.close() }
                    .buttonStyle(.bordered)
                    .disabled(draft.isBusy)
            }
            TranslationDraftNotice()
            if let report = draft.report {
                if report.status == .known(.pending) {
                    ThemeBanner(tone: .success, systemImage: "checkmark.circle.fill") {
                        Text("已送出，等待管理員確認")
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(.primary)
                    }
                } else {
                    LabeledContent("先前回報狀態") {
                        ThemeStatusChip(
                            text: report.status.roadLabel,
                            systemImage: report.status.roadSymbol,
                            tone: report.status.roadTone
                        )
                    }
                }
            } else {
                selectionAndForm
            }
            if let failure = draft.failure {
                ErrorMessageView(failure: failure)
            }
            Text("回報經管理員確認後才會影響路線；依使用者回報，未經官方查證。")
                .font(.footnote)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .themeCard(tone: .notice, padding: Theme.Spacing.md)
    }

    private var selectionAndForm: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            Text("使用目前定位，或長按地圖選擇回報位置。")
                .font(.subheadline)
                .foregroundStyle(.secondary)
            Button(action: useGPS) {
                Label("使用目前定位", systemImage: "location.fill")
                    .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
            }
            .buttonStyle(.bordered)
            if draft.isBusy { ProgressView() }
            if draft.point != nil && draft.segments.isEmpty && !draft.isBusy && draft.failure == nil {
                Text("此位置附近沒有可回報的步行路段。")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            if !draft.segments.isEmpty {
                Text("選擇路段").font(.subheadline.bold())
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    ForEach(draft.segments, id: \.edgeID) { segment in
                        let isSelected = draft.selectedEdgeID == segment.edgeID
                        let distance = segment.distanceM.formatted(.number.precision(.fractionLength(0...1)))
                        Button {
                            draft.select(segment.edgeID)
                        } label: {
                            HStack(spacing: Theme.Spacing.sm) {
                                Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                                    .foregroundStyle(isSelected ? Theme.accent : Theme.unknown)
                                    .accessibilityHidden(true)
                                Text(segment.name)
                                    .foregroundStyle(.primary)
                                    .multilineTextAlignment(.leading)
                                Spacer()
                                Text("\(distance) m")
                                    .font(.footnote.monospacedDigit())
                                    .foregroundStyle(.secondary)
                            }
                            .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
                        }
                        .buttonStyle(.bordered)
                        .tint(isSelected ? Theme.accent : Theme.unknown)
                        .accessibilityAddTraits(isSelected ? [.isSelected] : [])
                    }
                }
            }
            if draft.selectedEdgeID != nil {
                Picker("回報類型", selection: $draft.kind) {
                    ForEach(RoadReportKind.allCases, id: \.self) { kind in
                        Text(kind.roadLabel).tag(kind)
                    }
                }
                .pickerStyle(.segmented)
                if draft.kind == .congestion {
                    Picker("擁擠等級", selection: $draft.level) {
                        ForEach(1...5, id: \.self) { level in Text(level.formatted()).tag(level) }
                    }
                    Text("4–5 級表示明顯擁擠。").font(.footnote).foregroundStyle(.secondary)
                }
                TextField("附註（選填）", text: $draft.note, axis: .vertical)
                    .lineLimit(2...4)
                    .padding(Theme.Spacing.sm)
                    .background(
                        Theme.surface,
                        in: RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
                            .strokeBorder(Theme.border.opacity(0.6), lineWidth: 1)
                    )
                    .onChange(of: draft.note) { _, note in
                        if note.unicodeScalars.count > 280 {
                            draft.note = String(note.unicodeScalars.prefix(280))
                        }
                    }
                Button(action: submit) {
                    Text("送出回報")
                        .font(.headline)
                        .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
            }
        }
        .disabled(draft.isBusy)
    }
}

extension RoadReportKind {
    var roadLabel: String {
        switch self {
        case .closure: String(localized: "封閉")
        case .congestion: String(localized: "擁擠")
        }
    }

    var roadSymbol: String {
        switch self {
        case .closure: "xmark.octagon"
        case .congestion: "person.3"
        }
    }
}

extension RoadReportStatus {
    var roadLabel: String {
        switch self {
        case .pending: String(localized: "待審核")
        case .confirmed: String(localized: "已確認")
        case .rejected: String(localized: "已駁回")
        case .resolved: String(localized: "已解除")
        case .expired: String(localized: "已逾期")
        }
    }

    var roadTone: Theme.Tone {
        switch self {
        case .pending: .notice
        case .confirmed: .success
        case .rejected: .danger
        case .resolved, .expired: .unknown
        }
    }

    var roadSymbol: String {
        switch self {
        case .pending: "clock"
        case .confirmed: "checkmark.circle.fill"
        case .rejected: "xmark.circle"
        case .resolved: "checkmark.circle"
        case .expired: "clock.badge.xmark"
        }
    }
}

extension OpenAPIValue where Known == RoadReportStatus {
    var roadLabel: String {
        switch self {
        case .known(let status): status.roadLabel
        case .unknown: String(localized: "回報狀態未確認")
        }
    }

    var roadTone: Theme.Tone {
        switch self {
        case .known(let status): status.roadTone
        case .unknown: .unknown
        }
    }

    var roadSymbol: String {
        switch self {
        case .known(let status): status.roadSymbol
        case .unknown: "questionmark.circle"
        }
    }
}
