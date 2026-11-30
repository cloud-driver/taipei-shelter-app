#if DEBUG
import ANXINGKit
import SwiftUI

struct DevelopmentSettingsView: View {
    let model: AppModel
    @State private var address: String
    @State private var health: Health?
    @State private var failure: DisplayError?
    @State private var isWorking = false

    init(model: AppModel) {
        self.model = model
        _address = State(initialValue: model.serverURL?.absoluteString ?? "")
    }

    var body: some View {
        Form {
            Section {
                TextField("後端 Base URL", text: $address)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .onChange(of: address) {
                        health = nil
                        failure = nil
                    }
                Button("測試連線") { Task { await testConnection() } }
                Button("儲存網址") { Task { await save() } }
            } footer: {
                Text("儲存不同的伺服器網址會清除本機登入狀態。")
            }
            .disabled(isWorking)

            if isWorking {
                ProgressView()
            }
            if let health {
                Section("連線結果") {
                    LabeledContent(
                        "狀態",
                        value: health.status == .known(.ready) ? String(localized: "就緒") : health.status.rawValue
                    )
                    LabeledContent("API 版本", value: health.apiVersion)
                }
            }
            if let failure { ErrorMessageView(failure: failure) }
        }
        .navigationTitle("開發設定")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func testConnection() async {
        guard !isWorking else { return }
        isWorking = true
        defer { isWorking = false }
        failure = nil
        health = nil
        do {
            health = try await model.testConnection(to: address)
        } catch {
            failure = DisplayError(error)
        }
    }

    private func save() async {
        guard !isWorking else { return }
        isWorking = true
        defer { isWorking = false }
        failure = nil
        health = nil
        do {
            address = try await model.changeServer(to: address).absoluteString
        } catch {
            failure = DisplayError(error)
        }
    }
}
#endif
