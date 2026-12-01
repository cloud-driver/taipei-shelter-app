import ANXINGKit
import SwiftUI

struct EventAdminView: View {
    private struct Plan: Equatable {
        var mode: Event.Mode = .drill
        var selectedDistricts: Set<District> = []
        var duration = 60
        var earthquakeID: UUID?
    }

    let client: APIClient
    let current: Event?
    let onChanged: (Event?) async -> Void
    @State private var plan = Plan()
    @State private var reports: [Earthquake] = []
    @State private var reportsCursor: String?
    @State private var loadingReports = false
    @State private var reportFailure: DisplayError?
    @State private var pending: (plan: Plan, input: EventStartInput, key: UUID)?
    @State private var isSaving = false
    @State private var failure: DisplayError?
    @State private var result: Event?
    @State private var didEnd = false
    @State private var endReason: EndReason = .finished

    private enum EndReason: String, CaseIterable {
        case finished, switched
        var title: LocalizedStringKey {
            switch self {
            case .finished: "本次活動已結束"
            case .switched: "改用其他現場安排"
            }
        }
        var audit: String { self == .finished ? "本次活動已結束" : "改用其他現場安排" }
    }

    var body: some View {
        Form {
            if let active = didEnd ? nil : (result ?? current) {
                Section("目前事件") {
                    Text(active.title).font(.headline)
                    Picker("結束理由", selection: $endReason) {
                        ForEach(EndReason.allCases, id: \.self) { Text($0.title).tag($0) }
                    }
                    Button("結束事件", role: .destructive) { Task { await end(active) } }
                        .frame(minHeight: Theme.minTouchTarget)
                        .disabled(isSaving)
                    NavigationLink {
                        AnnouncementAdminView(client: client, eventID: active.eventID)
                    } label: { Label("發布事件公告", systemImage: "megaphone") }
                }
            } else {
                Section("開始事件") {
                    Picker("模式", selection: $plan.mode) {
                        Text("演練").tag(Event.Mode.drill)
                        Text("真實事件").tag(Event.Mode.real)
                    }
                    if plan.mode == .drill {
                        Picker("演練時間", selection: $plan.duration) {
                            ForEach([30, 60, 120], id: \.self) { minutes in
                                Text("\(minutes) 分鐘").tag(minutes)
                            }
                        }
                    } else {
                        Picker("氣象署地震報告", selection: $plan.earthquakeID) {
                            Text("選擇地震報告").tag(UUID?.none)
                            ForEach(reports) { quake in
                                Text(quake.occurredAt.formatted(date: .abbreviated, time: .shortened)
                                     + " · " + (quake.locationText ?? quake.magnitude.formatted()))
                                    .tag(Optional(quake.id))
                            }
                        }
                        if loadingReports { ProgressView() }
                        if reportsCursor != nil && !loadingReports {
                            Button("載入更多") { Task { await loadReports(reset: false) } }
                        }
                        if let reportFailure {
                            ErrorMessageView(failure: reportFailure)
                            Button("重新載入") { Task { await loadReports(reset: true) } }
                        }
                        Text("真實事件會立即開始，室內收容處所須依公告確認開設。")
                            .foregroundStyle(.secondary)
                    }
                    Button("開始事件") { Task { await start() } }
                        .frame(minHeight: Theme.minTouchTarget)
                        .disabled(isSaving || (plan.mode == .real && plan.earthquakeID == nil))
                }
                Section {
                    ForEach(District.allCases, id: \.self) { district in
                        Toggle(district.rawValue, isOn: Binding(
                            get: { plan.selectedDistricts.contains(district) },
                            set: { enabled in
                                if enabled { plan.selectedDistricts.insert(district) }
                                else { plan.selectedDistricts.remove(district) }
                            }
                        ))
                    }
                } header: { Text("行政區") } footer: { Text("未選行政區時涵蓋全臺北市。") }
            }
            if isSaving { ProgressView() }
            if let failure { ErrorMessageView(failure: failure) }
        }
        .navigationTitle("事件管理")
        .task(id: plan.mode) {
            if plan.mode == .real && reports.isEmpty { await loadReports(reset: true) }
        }
    }

    private func loadReports(reset: Bool) async {
        guard !loadingReports else { return }
        loadingReports = true
        defer { loadingReports = false }
        do {
            let page = try await client.earthquakes(cursor: reset ? nil : reportsCursor)
            guard !Task.isCancelled else { return }
            if reset { reports = [] }
            let existing = Set(reports.map(\.id))
            reports += page.items.filter { !existing.contains($0.id) }
            reportsCursor = page.nextCursor
            reportFailure = nil
        } catch {
            if !Task.isCancelled { reportFailure = DisplayError(error) }
        }
    }

    private func start() async {
        guard !isSaving else { return }
        isSaving = true
        defer { isSaving = false }
        if pending?.plan != plan {
            let now = Date.now
            let isDrill = plan.mode == .drill
            let districts = District.allCases.filter { plan.selectedDistricts.contains($0) }
            let input = EventStartInput(
                mode: plan.mode, title: isDrill ? "臺北市避難演練" : "地震後分流",
                earthquakeID: isDrill ? nil : plan.earthquakeID,
                startsAt: isDrill ? now : nil,
                endsAt: isDrill ? now.addingTimeInterval(Double(plan.duration) * 60) : nil,
                districts: districts.isEmpty ? nil : districts,
                reason: isDrill ? "開始演練" : "依氣象署報告開始分流"
            )
            pending = (plan, input, UUID())
        }
        guard let pending else { return }
        do {
            let event = try await client.startEvent(pending.input, idempotencyKey: pending.key)
            result = event
            didEnd = false
            self.pending = nil
            failure = nil
            await onChanged(event)
        } catch { if !Task.isCancelled { failure = DisplayError(error) } }
    }

    private func end(_ event: Event) async {
        guard !isSaving else { return }
        isSaving = true
        defer { isSaving = false }
        do {
            _ = try await client.endEvent(event.eventID, .init(reason: endReason.audit))
            result = nil
            didEnd = true
            failure = nil
            await onChanged(nil)
        } catch { if !Task.isCancelled { failure = DisplayError(error) } }
    }
}

struct AnnouncementAdminView: View {
    let client: APIClient
    let eventID: UUID
    @State private var title = ""
    @State private var message = ""
    @State private var failure: DisplayError?
    @State private var published: EventAnnouncement?
    @State private var isSending = false
    @State private var pending: (title: String, message: String, key: UUID)?

    var body: some View {
        Form {
            Section("公告範本") {
                Button("場所資訊更新") { apply(title: "場所資訊更新", message: "場所資訊已更新，請在安行查看目前狀態。") }
                Button("路線資訊更新") { apply(title: "路線資訊更新", message: "請開啟安行查看目前的步行參考路線。") }
                #if DEBUG
                Button("測試公告文字檢查") { apply(title: "地震速報", message: "這是用來測試伺服器拒絕的範例。") }
                #endif
            }
            Section {
                TextField("公告標題", text: $title)
                TextField("公告內容", text: $message, axis: .vertical)
                    .lineLimit(3...8)
                Button("發布公告") { Task { await publish() } }
                    .frame(minHeight: Theme.minTouchTarget)
                    .disabled(isSending || title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                              || message.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            } footer: { Text("公告只提供安行內的參考資訊，請避免使用容易被誤認為警報或官方指示的用語。") }
            if isSending { ProgressView() }
            if let failure { ErrorMessageView(failure: failure) }
            if let published {
                ThemeBanner(tone: .success, systemImage: "checkmark.circle") {
                    Text("公告已發布")
                    Text(published.title).font(.subheadline)
                }
            }
        }
        .navigationTitle("發布事件公告")
    }

    private func apply(title: String, message: String) {
        self.title = title
        self.message = message
        published = nil
        failure = nil
    }

    private func publish() async {
        guard !isSending else { return }
        isSending = true
        defer { isSending = false }
        if pending?.title != title || pending?.message != message { pending = (title, message, UUID()) }
        guard let pending else { return }
        do {
            published = try await client.publishAnnouncement(
                eventID: eventID, .init(title: pending.title, body: pending.message), idempotencyKey: pending.key
            )
            failure = nil
            self.pending = nil
            title = ""
            message = ""
        } catch { if !Task.isCancelled { failure = DisplayError(error) } }
    }
}

struct ShelterOpeningAdminView: View {
    @Environment(\.dismiss) private var dismiss
    let client: APIClient
    let eventID: UUID
    let shelter: Shelter
    let onSaved: (ShelterOpeningUpdate) -> Void
    @State private var status: ShelterOpeningInput.Status
    @State private var basis: String
    @State private var url: String
    @State private var publishedAt: Date
    @State private var expectedVersion: Int?
    @State private var isSaving = false
    @State private var failure: DisplayError?

    init(client: APIClient, eventID: UUID, shelter: Shelter, onSaved: @escaping (ShelterOpeningUpdate) -> Void) {
        self.client = client
        self.eventID = eventID
        self.shelter = shelter
        self.onSaved = onSaved
        _status = State(initialValue: shelter.opening.flatMap { ShelterOpeningInput.Status(rawValue: $0.status.rawValue) } ?? .unknown)
        _basis = State(initialValue: shelter.opening?.basisSource ?? "")
        _url = State(initialValue: shelter.opening?.basisURL?.absoluteString ?? "")
        _publishedAt = State(initialValue: shelter.opening?.basisPublishedAt ?? .now)
        _expectedVersion = State(initialValue: shelter.opening?.version)
    }

    var body: some View {
        Form {
            Section {
                Text(shelter.name).font(.headline)
                Picker("開設狀態", selection: $status) {
                    Text("未確認").tag(ShelterOpeningInput.Status.unknown)
                    Text("已開設").tag(ShelterOpeningInput.Status.open)
                    Text("已關閉").tag(ShelterOpeningInput.Status.closed)
                }
                if status != .unknown {
                    TextField("公告來源", text: $basis)
                    TextField("公告網址（選填）", text: $url)
                        .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                    DatePicker("公告發布時間", selection: $publishedAt, in: ...Date.now)
                }
            } footer: { Text("開設狀態以區公所或官方公告為依據。") }
            if let failure { ErrorMessageView(failure: failure) }
            Button("儲存") { Task { await save() } }
                .frame(minHeight: Theme.minTouchTarget)
                .disabled(isSaving || (status != .unknown && basis.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty))
        }
        .navigationTitle("場所開設狀態")
    }

    private func save() async {
        guard !isSaving else { return }
        isSaving = true
        defer { isSaving = false }
        let known = status != .unknown
        let location = url.trimmingCharacters(in: .whitespacesAndNewlines)
        if known && !location.isEmpty && URL(string: location)?.host == nil {
            failure = DisplayError(AppIssue.invalidOpeningURL)
            return
        }
        do {
            let update = try await client.setShelterOpening(shelter.shelterID, .init(
                eventID: eventID, status: status, basisSource: known ? basis : nil,
                basisURL: known && !location.isEmpty ? URL(string: location) : nil,
                basisPublishedAt: known ? publishedAt : nil, expectedVersion: expectedVersion,
                reason: known ? "依公告更新開設狀態" : "清除開設依據"
            ))
            onSaved(update)
            dismiss()
        } catch let error as APIError where error.code == "VERSION_CONFLICT" {
            if let catalog = try? await client.allShelters(eventID: eventID),
               let current = catalog.items.first(where: { $0.shelterID == shelter.shelterID }) {
                let opening = current.opening
                expectedVersion = opening?.version
                status = opening.flatMap { ShelterOpeningInput.Status(rawValue: $0.status.rawValue) } ?? .unknown
                basis = opening?.basisSource ?? ""
                url = opening?.basisURL?.absoluteString ?? ""
                publishedAt = opening?.basisPublishedAt ?? .now
            }
            failure = DisplayError(error)
        } catch { if !Task.isCancelled { failure = DisplayError(error) } }
    }
}
