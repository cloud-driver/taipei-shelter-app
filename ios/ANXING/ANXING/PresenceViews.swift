import ANXINGKit
import SwiftUI

struct PresenceCard: View {
    let model: PresenceModel
    let onRate: (CheckIn) -> Void

    var body: some View {
        TimelineView(.periodic(from: .now, by: 15)) { timeline in
            if let current = model.current {
                VStack(alignment: .leading, spacing: 8) {
                    Text("在場：\(current.shelterName)").font(.headline)
                    if let occupancy = model.occupancy {
                        Text("App 已報到在場人數：\(occupancy.activeAppUsers)")
                        Text("只計算使用 App 報到的帳號。")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                    ratingButton(current, now: timeline.date)
                    if model.departurePending {
                        Text("離場尚未同步，請再試一次。").foregroundStyle(.secondary)
                    }
                    Button("我已離開") { Task { await model.depart(current) } }
                        .buttonStyle(.bordered)
                        .disabled(model.isWriting)
                }
            } else if let departed = model.recentDeparture, departed.canRate(at: timeline.date) {
                VStack(alignment: .leading, spacing: 8) {
                    Text("已離開：\(departed.shelterName)").font(.headline)
                    ratingButton(departed, now: timeline.date)
                }
            }
        }
    }

    @ViewBuilder
    private func ratingButton(_ checkIn: CheckIn, now: Date) -> some View {
        if checkIn.canRate(at: now) {
            Button("評分") { onRate(checkIn) }.buttonStyle(.bordered)
        }
    }
}

struct CrowdRatingView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.locale) private var locale

    let model: PresenceModel
    @State var checkIn: CheckIn
    @State private var isSending = false
    @State private var windowClosed = false
    @State private var failure: DisplayError?

    init(model: PresenceModel, checkIn: CheckIn) {
        self.model = model
        _checkIn = State(initialValue: checkIn)
    }

    var body: some View {
        NavigationStack {
            TimelineView(.periodic(from: .now, by: 5)) { timeline in
                Form {
                    Section {
                        Text(checkIn.shelterName).font(.headline)
                        Text("評分截止：\(checkIn.ratingDeadline.formatted(taipeiTime))")
                    }
                    if let level = checkIn.ratingLevel {
                        Text("已送出評分：\(level)")
                    } else if windowClosed || !checkIn.canRate(at: timeline.date) {
                        Text("評分時間已截止。")
                    } else {
                        Section("現場擁擠程度") {
                            ForEach(1...5, id: \.self) { level in
                                Button {
                                    Task { await submit(level) }
                                } label: {
                                    Text("\(level) · \(label(for: level))")
                                }
                                .disabled(isSending)
                            }
                        }
                    }
                    if let failure { ErrorMessageView(failure: failure) }
                }
            }
            .navigationTitle("擁擠評分")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("關閉") { dismiss() }.disabled(isSending)
                }
            }
            .interactiveDismissDisabled(isSending)
        }
    }

    private var taipeiTime: Date.FormatStyle {
        Date.FormatStyle(
            date: .abbreviated, time: .shortened,
            locale: locale, timeZone: TimeZone(identifier: "Asia/Taipei")!
        )
    }

    private func label(for level: Int) -> String {
        switch level {
        case 1: String(localized: "很空")
        case 2: String(localized: "人少")
        case 3: String(localized: "普通")
        case 4: String(localized: "擁擠")
        default: String(localized: "擁擠到需要分流")
        }
    }

    private func submit(_ level: Int) async {
        guard !isSending else { return }
        isSending = true
        failure = nil
        defer { isSending = false }
        do {
            checkIn = try await model.rate(checkIn, level: level)
        } catch let error as APIError where error.code == "RATING_WINDOW_CLOSED" {
            windowClosed = true
        } catch let error as APIError where error.code == "RATING_ALREADY_SUBMITTED" {
            if let saved = try? await model.fetchCheckIn(checkIn.id) {
                checkIn = saved
            } else {
                failure = DisplayError(error)
            }
        } catch {
            failure = DisplayError(error)
        }
    }
}

extension CheckIn {
    func canRate(at now: Date = .now) -> Bool {
        ratingLevel == nil && departureMethod != .known(.eventEnded) && now < ratingDeadline
    }
}

struct PresenceSampling: ViewModifier {
    struct Target: Equatable {
        let id: UUID
        let center: Coordinates
        let isDeparture: Bool
    }

    @Environment(\.scenePhase) private var scenePhase
    @State private var isVisible = false
    let location: NavigationLocation
    let presence: PresenceModel?
    let target: Target?
    let policy: Policy
    let onSamples: (Target, [GPSFix]) -> Void

    private var activeTarget: Target? {
        scenePhase == .active && isVisible && location.isAuthorized ? target : nil
    }

    func body(content: Content) -> some View {
        content
            .onAppear { isVisible = true }
            .onDisappear { isVisible = false }
            .task(id: activeTarget) {
                guard let target = activeTarget else { return }
                var collector = PresenceGPSCollector(
                    policy: policy, center: target.center, direction: target.isDeparture ? .departure : .arrival
                )
                while !Task.isCancelled {
                    if let fix = try? await location.presenceFix(), !Task.isCancelled {
                        let now = Date.now
                        let allowed = !target.isDeparture || presence?.allowsDepartureFix(
                            fix, checkInID: target.id, center: target.center, policy: policy, now: now
                        ) == true
                        if allowed, let samples = collector.record(fix, now: now) {
                            onSamples(target, samples)
                            return
                        }
                    }
                    do {
                        try await Task.sleep(for: .seconds(2))
                    } catch {
                        return
                    }
                }
            }
    }
}

struct CrowdOverrideView: View {
    private enum Reason: String, CaseIterable, Identifiable {
        case crowded, cleared, drill
        var id: Self { self }

        var label: String {
            switch self {
            case .crowded: String(localized: "現場回報擁擠")
            case .cleared: String(localized: "分流演練結束")
            case .drill: String(localized: "測試演練")
            }
        }
    }

    @Environment(\.dismiss) private var dismiss
    let client: APIClient
    let event: Event
    let shelter: Shelter
    let onSaved: (CrowdOverride) async -> Void

    @State private var action: CrowdOverrideAction = .forcePause
    @State private var minutes = 15
    @State private var reason: Reason = .drill
    @State private var isSaving = false
    @State private var failure: DisplayError?

    var body: some View {
        NavigationStack {
            Form {
                Text(shelter.name).font(.headline)
                Picker("推薦設定", selection: $action) {
                    Text("暫停推薦").tag(CrowdOverrideAction.forcePause)
                    Text("解除擁擠限制").tag(CrowdOverrideAction.forceAllow)
                    Text("自動").tag(CrowdOverrideAction.auto)
                }
                if action != .auto {
                    Picker("有效時間", selection: $minutes) {
                        ForEach([15, 30, 60], id: \.self) { Text("\($0) 分鐘").tag($0) }
                    }
                    Text("有效時間最晚到演練結束。").font(.footnote).foregroundStyle(.secondary)
                }
                Picker("理由", selection: $reason) {
                    ForEach(Reason.allCases) { Text($0.label).tag($0) }
                }
                if let failure { ErrorMessageView(failure: failure) }
            }
            .navigationTitle("擁擠設定")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }.disabled(isSaving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("儲存") { Task { await save() } }
                        .disabled(isSaving || event.endsAt.map { $0 <= .now } == true)
                }
            }
            .interactiveDismissDisabled(isSaving)
        }
    }

    private func save() async {
        guard !isSaving else { return }
        isSaving = true
        failure = nil
        defer { isSaving = false }
        let requested = Date().addingTimeInterval(Double(minutes * 60))
        let expiry = action == .auto ? nil : min(requested, event.endsAt ?? requested)
        let input = CrowdOverrideInput(eventID: event.eventID, action: action, expiresAt: expiry, reason: reason.label)
        do {
            let result = try await client.overrideShelterCrowd(shelterID: shelter.shelterID, input)
            await onSaved(result)
            dismiss()
        } catch {
            failure = DisplayError(error)
        }
    }
}
