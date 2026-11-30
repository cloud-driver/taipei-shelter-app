import ANXINGKit
import SwiftUI

struct HomeView: View {
    let client: APIClient
    let reportFailure: @MainActor ((any Error)?) -> Void
    @State private var user: User?
    @State private var event: HomeEvent?
    @State private var isLoading = false

    var body: some View {
        List {
            HomeSections(user: user, event: event)
            if isLoading && event == nil {
                ProgressView("正在查詢演練")
            }
        }
        .task { await load() }
        .refreshable { await load() }
    }

    private func load() async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            user = try await client.currentUser()
            let active = try await client.activeEvent()
            event = .active(active, shelters: nil)
            do {
                let page = try await client.shelters(eventID: active.eventID)
                event = .active(active, shelters: page.items)
                reportFailure(nil)
            } catch {
                reportFailure(error)
            }
        } catch let error as APIError where error.code == "NO_ACTIVE_EVENT" {
            event = .inactive
            reportFailure(nil)
        } catch {
            event = nil
            reportFailure(error)
        }
    }
}

private enum HomeEvent {
    case inactive
    case active(Event, shelters: [Shelter]?)
}

private struct HomeSections: View {
    let user: User?
    let event: HomeEvent?

    private static let taipeiDate = Date.FormatStyle(
        date: .abbreviated, time: .shortened,
        locale: Locale(identifier: "zh_TW"), timeZone: TimeZone(identifier: "Asia/Taipei")!
    )

    var body: some View {
        if let user {
            Section("帳號") {
                LabeledContent("角色", value: roleLabel(user.role))
            }
        }
        switch event {
        case .inactive:
            Section("事件") {
                Text("目前沒有進行中的演練")
            }
        case let .active(event, shelters):
            Section("事件") {
                Text(event.title).font(.headline)
                LabeledContent("模式", value: modeLabel(event.mode))
                LabeledContent("開始（臺北時間）", value: event.startsAt.formatted(Self.taipeiDate))
                LabeledContent(
                    "結束（臺北時間）", value: event.endsAt?.formatted(Self.taipeiDate) ?? "未指定"
                )
                Text(event.notice)
            }
            if let shelters {
                Section("場所") {
                    if shelters.isEmpty { Text("目前沒有場所") }
                    ForEach(shelters, id: \.shelterID) { ShelterRow(shelter: $0) }
                }
            }
        case nil:
            EmptyView()
        }
    }

    private func roleLabel(_ role: OpenAPIValue<User.Role>) -> String {
        switch role {
        case .known(.member): "一般使用者"
        case .known(.admin): "管理員"
        case .unknown: "未知角色"
        }
    }

    private func modeLabel(_ mode: OpenAPIValue<Event.Mode>) -> String {
        switch mode {
        case .known(.drill): "演練"
        case .known(.real): "真實事件"
        case .unknown: "未知模式"
        }
    }
}

private struct ShelterRow: View {
    let shelter: Shelter

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(shelter.name).font(.headline).foregroundStyle(.primary)
            Text("\(shelter.district.rawValue) · \(kind)")
            Text(navigation)
            Text(entrance)
        }
        .foregroundStyle(.secondary)
        .font(.subheadline)
        .padding(.vertical, 4)
    }

    private var kind: String {
        switch shelter.kind {
        case .known(.refuge): "室外空曠處"
        case .known(.shelter): "室內收容處所"
        case .unknown: "類型未知"
        }
    }

    private var navigation: String {
        if shelter.navigationEnabled { return "可導航" }
        let reason: String = switch shelter.navigationDisabledReason {
        case .known(.closed): "場所關閉"
        case .known(.unmapped): "缺少可用座標"
        case .known(.unknownStatus): "開設狀態未知"
        case .known(.crowdPaused): "因擁擠暫停"
        case .known(.openingUnconfirmed): "開設待確認"
        case .unknown, nil: "原因未確認"
        }
        return "不可導航：\(reason)"
    }

    private var entrance: String {
        guard shelter.entrance?.verification == .known(.fieldVerified) else {
            return "入口無障礙：未查核"
        }
        switch shelter.entranceStepFree {
        case .known(.yes): return "入口階梯：已查核無階梯"
        case .known(.no): return "入口階梯：已查核有階梯"
        case .known(.unknown), .unknown: return "入口無障礙：未查核"
        }
    }
}

#if DEBUG
#Preview("演練首頁") {
    NavigationStack {
        List {
            if let user = previewFixture(User.self, "user"),
               let event = previewFixture(Event.self, "event"),
               let shelters = previewFixture(ShelterPage.self, "shelter-page") {
                HomeSections(user: user, event: .active(event, shelters: shelters.items))
            } else {
                Text("無法讀取 OpenAPI 預覽範例")
            }
        }
        .navigationTitle("安行")
    }
}

private func previewFixture<T: Decodable>(_ type: T.Type, _ name: String) -> T? {
    guard let url = Bundle.main.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"),
          let data = try? Data(contentsOf: url)
    else { return nil }
    return try? ANXINGJSON.decoder().decode(type, from: data)
}
#endif
