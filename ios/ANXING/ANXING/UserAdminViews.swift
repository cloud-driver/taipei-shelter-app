import ANXINGKit
import SwiftUI

struct UserAdminView: View {
    let client: APIClient
    @State private var items: [AdminUser] = []
    @State private var cursor: String?
    @State private var failure: DisplayError?
    @State private var loading = false
    @State private var hasLoaded = false

    var body: some View {
        List {
            if let failure { ErrorMessageView(failure: failure) }
            ForEach(items) { user in
                NavigationLink {
                    AccessEditor(client: client, user: user) { updated in
                        if let index = items.firstIndex(where: { $0.id == updated.id }) {
                            items[index] = updated
                        }
                    }
                } label: {
                    VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                        Text(user.id.uuidString.lowercased()).font(.footnote.monospaced())
                        Text(user.role.rawValue == "admin" ? "管理員" : "一般成員").font(.headline)
                        Text(user.status.rawValue == "disabled" ? "已停用" : "有效").foregroundStyle(.secondary)
                    }
                    .frame(minHeight: Theme.minTouchTarget)
                    .accessibilityElement(children: .combine)
                }
            }
            if cursor != nil && !loading { Button("載入更多") { Task { await load(reset: false) } } }
            if loading { ProgressView() }
            if hasLoaded && items.isEmpty { Text("目前沒有帳號").foregroundStyle(.secondary) }
        }
        .navigationTitle("帳號管理")
        .task { await load(reset: true) }
        .refreshable { await load(reset: true) }
    }

    private func load(reset: Bool) async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        do {
            let page = try await client.adminUsers(cursor: reset ? nil : cursor)
            guard !Task.isCancelled else { return }
            if reset { items = [] }
            let existing = Set(items.map(\.id))
            items += page.items.filter { !existing.contains($0.id) }
            cursor = page.nextCursor
            failure = nil
            hasLoaded = true
        } catch { if !Task.isCancelled { failure = DisplayError(error) } }
    }
}

private struct AccessEditor: View {
    @Environment(\.dismiss) private var dismiss
    let client: APIClient
    let onSaved: (AdminUser) -> Void
    @State private var user: AdminUser
    @State private var role: User.Role
    @State private var status: AdminUser.Status
    @State private var reason: Reason = .maintenance
    @State private var saving = false
    @State private var failure: DisplayError?

    enum Reason: String, CaseIterable {
        case maintenance, access, restoration
        var title: LocalizedStringKey {
            switch self {
            case .maintenance: "課程帳號維護"
            case .access: "調整使用權限"
            case .restoration: "恢復帳號使用"
            }
        }
        var audit: String {
            switch self {
            case .maintenance: "課程帳號維護"
            case .access: "調整使用權限"
            case .restoration: "恢復帳號使用"
            }
        }
    }

    init(client: APIClient, user: AdminUser, onSaved: @escaping (AdminUser) -> Void) {
        self.client = client
        self.onSaved = onSaved
        _user = State(initialValue: user)
        _role = State(initialValue: User.Role(rawValue: user.role.rawValue) ?? .member)
        _status = State(initialValue: AdminUser.Status(rawValue: user.status.rawValue) ?? .disabled)
    }

    var body: some View {
        Form {
            Text(user.id.uuidString.lowercased()).font(.footnote.monospaced()).textSelection(.enabled)
            Picker("角色", selection: $role) {
                Text("一般成員").tag(User.Role.member)
                Text("管理員").tag(User.Role.admin)
            }
            Picker("帳號狀態", selection: $status) {
                Text("有效").tag(AdminUser.Status.active)
                Text("已停用").tag(AdminUser.Status.disabled)
            }
            Picker("異動理由", selection: $reason) {
                ForEach(Reason.allCases, id: \.self) { Text($0.title).tag($0) }
            }
            if let failure { ErrorMessageView(failure: failure) }
            Button("儲存") { Task { await save() } }
                .frame(minHeight: Theme.minTouchTarget)
                .disabled(saving || (role.rawValue == user.role.rawValue && status.rawValue == user.status.rawValue))
        }
        .navigationTitle("帳號權限")
    }

    private func save() async {
        guard !saving else { return }
        saving = true
        defer { saving = false }
        do {
            let updated = try await client.updateUserAccess(user.id, .init(
                role: role, status: status, expectedVersion: user.version, reason: reason.audit
            ))
            onSaved(updated)
            dismiss()
        } catch let error as APIError where error.code == "VERSION_CONFLICT" {
            if let latest = try? await client.adminUsers(userID: user.id).items.first {
                user = latest
                if let knownRole = User.Role(rawValue: latest.role.rawValue) { role = knownRole }
                if let knownStatus = AdminUser.Status(rawValue: latest.status.rawValue) { status = knownStatus }
                onSaved(latest)
            }
            failure = DisplayError(error)
        } catch { if !Task.isCancelled { failure = DisplayError(error) } }
    }
}
