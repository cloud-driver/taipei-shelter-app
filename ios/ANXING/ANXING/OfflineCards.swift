import ANXINGKit
import Photos
import SwiftUI
import UIKit

struct OfflineCardList: View {
    @Environment(\.locale) private var locale
    @State private var adding = false
    @State private var deleteCandidate: SavedEvacuationCard?
    @State private var failure: DisplayError?
    let model: AppModel

    private var canAdd: Bool {
        model.canUseOnlineFeatures && model.offline.isReady && model.offline.cards.count < OfflineStore.cardLimit
    }

    var body: some View {
        List {
            TranslationDraftNotice()
            Section {
                if model.offline.cards.isEmpty { Text("尚未儲存避難卡。") }
                ForEach(model.offline.cards) { saved in
                    NavigationLink {
                        OfflineCardDetail(id: saved.id, model: model)
                    } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(verbatim: saved.title).font(.headline)
                            Text(verbatim: offlineDate(saved.createdAt, locale: locale))
                                .font(.subheadline).foregroundStyle(.secondary)
                        }
                        .accessibilityElement(children: .combine)
                    }
                    .swipeActions {
                        Button("刪除", role: .destructive) { deleteCandidate = saved }
                    }
                    .accessibilityAction(named: Text("刪除")) { deleteCandidate = saved }
                }
            } footer: {
                let count = model.offline.cards.count
                let limit = OfflineStore.cardLimit
                Text("已儲存 \(count)／\(limit) 張避難卡")
            }
            if !model.canUseOnlineFeatures {
                Text("新增避難卡需要網路與登入。")
            }
            if let failure { ErrorMessageView(failure: failure) }
        }
        .navigationTitle("避難卡")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("新增避難卡") { adding = true }.disabled(!canAdd)
            }
        }
        .sheet(isPresented: $adding) { OfflineCardEditor(model: model, isPresented: $adding) }
        .confirmationDialog(
            "刪除避難卡", isPresented: Binding(
                get: { deleteCandidate != nil }, set: { if !$0 { deleteCandidate = nil } }
            ), titleVisibility: .visible, presenting: deleteCandidate
        ) { saved in
            Button("刪除", role: .destructive) { Task { await delete(saved) } }
            Button("取消", role: .cancel) { }
        }
    }

    private func delete(_ saved: SavedEvacuationCard) async {
        failure = nil
        do {
            try await model.offline.deleteCard(saved.id)
        } catch {
            failure = DisplayError(error)
        }
    }
}

private struct OfflineCardDetail: View {
    @Environment(\.locale) private var locale
    @State private var editing = false
    @State private var export: OfflineCardPNG?
    @State private var exportFailed = false
    let id: UUID
    let model: AppModel

    var body: some View {
        if let saved = model.offline.cards.first(where: { $0.id == id }) {
            ScrollView {
                OfflineCardDocument(saved: saved, bundle: model.offline.bundle, interactive: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding()
            }
            .navigationTitle("避難卡")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Button("編輯避難卡") { editing = true }
                        Button("匯出") { prepareExport(saved) }
                    } label: {
                        Label("避難卡操作", systemImage: "ellipsis.circle")
                    }
                }
            }
            .sheet(isPresented: $editing) {
                OfflineCardEditor(model: model, isPresented: $editing, saved: saved)
            }
            .sheet(item: $export) { png in
                OfflineCardExport(saved: saved, bundle: model.offline.bundle, png: png)
            }
            .alert("無法製作避難卡圖片。", isPresented: $exportFailed) {
                Button("關閉", role: .cancel) { }
            }
        } else {
            Text("無法讀取這張避難卡。")
        }
    }

    private func prepareExport(_ saved: SavedEvacuationCard) {
        let document = OfflineCardDocument(saved: saved, bundle: model.offline.bundle, interactive: false)
            .padding(24)
            .frame(width: 540, alignment: .leading)
            .background(.white)
            .environment(\.locale, locale)
            .environment(\.dynamicTypeSize, .large)
            .environment(\.colorScheme, .light)
        let renderer = ImageRenderer(content: document)
        renderer.scale = 2
        if let image = renderer.uiImage, let data = image.pngData() {
            export = OfflineCardPNG(image: image, data: data)
        } else {
            exportFailed = true
        }
    }
}

private struct OfflineCardDocument: View {
    @Environment(\.locale) private var locale
    let saved: SavedEvacuationCard
    let bundle: OfflineBundle?
    let interactive: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            TranslationDraftNotice()
            VStack(alignment: .leading, spacing: 6) {
                Text("地震避難卡").font(.subheadline).foregroundStyle(.secondary)
                Text(verbatim: saved.title).font(.title).bold().accessibilityAddTraits(.isHeader)
                if let point = saved.meetingPoint {
                    Text("家人集合點").font(.headline)
                    Text(verbatim: point)
                }
            }
            Divider()
            destinationGroup("室外空曠處", saved.card.refuge)
            destinationGroup("收容處所", saved.card.shelter)
            Divider()
            OfflineGuidanceContent(
                guidance: OfflineGuidance(bundle: bundle), notices: OfflineCardNotice.messages, interactive: interactive
            )
            Divider()
            VStack(alignment: .leading, spacing: 4) {
                Text("名冊版本 \(saved.card.catalogVersion)")
                Text("路網版本 \(saved.card.graphVersion)")
                let date = offlineDate(saved.card.generatedAt, locale: locale)
                Text("製作時間（臺北時間）\(date)")
            }
            .font(.footnote)
            .foregroundStyle(.secondary)
            .accessibilityElement(children: .combine)
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    private func destinationGroup(
        _ title: LocalizedStringKey, _ destinations: [EvacuationCard.Destination]
    ) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title).font(.headline).accessibilityAddTraits(.isHeader)
            if destinations.isEmpty { Text("沒有可步行抵達的名冊場所。") }
            ForEach(destinations, id: \.shelterID) { place in
                let details = place.cardDetails(locale: locale)
                VStack(alignment: .leading, spacing: 4) {
                    Text(verbatim: place.name).font(.headline)
                    ForEach(details.indices, id: \.self) { index in
                        Text(verbatim: details[index])
                    }
                }
                .padding(.vertical, 4)
                .accessibilityElement(children: .combine)
            }
        }
    }
}

extension EvacuationCard.Destination {
    func cardDetails(locale: Locale) -> [String] {
        let minutes = self.minutes.formatted(.number.locale(locale))
        let slow = minutesSlow.formatted(.number.locale(locale))
        let distance = distanceM.formatted(.number.locale(locale))
        var details = [district]
        if let address { details.append(address) }
        details.append(String(localized: "步行約 \(minutes) 分鐘，慢速約 \(slow) 分鐘"))
        details.append(String(localized: "距離約 \(distance) 公尺"))
        details.append(entranceVerified ? String(localized: "入口已查核") : String(localized: "入口未查核"))
        return details
    }
}

private struct OfflineCardPNG: Identifiable {
    let id = UUID()
    let image: UIImage
    let data: Data
}

private struct OfflineCardExport: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.locale) private var locale
    @State private var feedback: String?
    @State private var saving = false
    @State private var sharing = false
    let saved: SavedEvacuationCard
    let bundle: OfflineBundle?
    let png: OfflineCardPNG

    var body: some View {
        NavigationStack {
            List {
                Image(uiImage: png.image)
                    .resizable()
                    .scaledToFit()
                    .frame(maxWidth: .infinity, maxHeight: 280)
                    .accessibilityLabel("避難卡預覽")
                TranslationDraftNotice()
                Button("存到相簿") { Task { await saveToPhotos() } }.disabled(saving)
                Button("分享") { sharing = true }
                Button("列印") { printCard() }
                if let feedback { Text(verbatim: feedback).foregroundStyle(.secondary) }
            }
            .navigationTitle("匯出避難卡")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("關閉") { dismiss() } }
            }
        }
        .sheet(isPresented: $sharing) {
            OfflineCardShare(image: png.image) { sharing = false }
        }
    }

    private func saveToPhotos() async {
        saving = true
        defer { saving = false }
        let authorization = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
        guard authorization == .authorized || authorization == .limited else {
            feedback = String(localized: "請允許將避難卡加入相簿。")
            return
        }
        let data = png.data
        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetCreationRequest.forAsset().addResource(with: .photo, data: data, options: nil)
            }
            feedback = String(localized: "避難卡已存到相簿。")
        } catch {
            feedback = String(localized: "無法將避難卡存到相簿。")
        }
    }

    private func printCard() {
        guard UIPrintInteractionController.isPrintingAvailable,
              let pdf = OfflineCardPDF.make(saved: saved, bundle: bundle, locale: locale) else {
            feedback = String(localized: "目前無法列印避難卡。")
            return
        }
        let info = UIPrintInfo(dictionary: nil)
        info.jobName = saved.title
        info.outputType = .general
        info.orientation = .portrait
        let controller = UIPrintInteractionController.shared
        controller.printInfo = info
        controller.printingItem = pdf
        if !controller.present(animated: true, completionHandler: nil) {
            feedback = String(localized: "目前無法列印避難卡。")
        }
    }
}

private struct OfflineCardShare: UIViewControllerRepresentable {
    let image: UIImage
    let onFinish: @MainActor () -> Void

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let controller = UIActivityViewController(activityItems: [image], applicationActivities: nil)
        let onFinish = onFinish
        controller.completionWithItemsHandler = { _, _, _, _ in
            Task { @MainActor in onFinish() }
        }
        return controller
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) { }
}
