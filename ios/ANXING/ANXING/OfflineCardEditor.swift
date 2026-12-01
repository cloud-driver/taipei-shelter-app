import ANXINGKit
import MapKit
import SwiftUI

struct OfflineCardEditor: View {
    private enum TitlePreset: CaseIterable, Hashable {
        case home, work, school, custom

        var label: String {
            switch self {
            case .home: String(localized: "住家")
            case .work: String(localized: "公司")
            case .school: String(localized: "學校")
            case .custom: String(localized: "自訂")
            }
        }
    }

    @Binding private var isPresented: Bool
    @State private var preset = TitlePreset.home
    @State private var customTitle: String
    @State private var meetingPoint: String
    @State private var location = NavigationLocation()
    @State private var chosenLocation: Coordinates?
    @State private var showsMap = false
    @State private var waitingForPermission = false
    @State private var locationTask: Task<Void, Never>?
    @State private var isSaving = false
    @State private var failure: DisplayError?

    let model: AppModel
    let saved: SavedEvacuationCard?

    init(model: AppModel, isPresented: Binding<Bool>, saved: SavedEvacuationCard? = nil) {
        self.model = model
        self.saved = saved
        _isPresented = isPresented
        _customTitle = State(initialValue: saved?.title ?? "")
        _meetingPoint = State(initialValue: saved?.meetingPoint ?? "")
    }

    private var title: String {
        if saved == nil, preset != .custom { return preset.label }
        return customTitle.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    var body: some View {
        NavigationStack {
            Form {
                TranslationDraftNotice()
                Section {
                    if saved == nil {
                        Picker("標題", selection: $preset) {
                            ForEach(TitlePreset.allCases, id: \.self) { choice in
                                Text(choice.label).tag(choice)
                            }
                        }
                    }
                    if saved != nil || preset == .custom {
                        TextField("避難卡標題", text: $customTitle)
                    }
                    TextField("家人集合點（選填）", text: $meetingPoint, axis: .vertical)
                }
                if saved == nil {
                    Section {
                        Button {
                            chooseCurrentLocation()
                        } label: {
                            Label("使用目前位置", systemImage: "location.fill")
                        }
                        .disabled(!model.canUseOnlineFeatures || locationTask != nil)
                        Button {
                            showsMap = true
                        } label: {
                            Label("在地圖上選擇位置", systemImage: "map")
                        }
                        .disabled(!model.canUseOnlineFeatures)
                        if locationTask != nil { ProgressView("正在取得位置") }
                        if chosenLocation != nil {
                            Label {
                                Text("已選擇位置").font(.subheadline.weight(.medium))
                            } icon: {
                                Image(systemName: "checkmark.circle.fill")
                                    .foregroundStyle(Theme.success)
                            }
                        }
                        if !model.canUseOnlineFeatures {
                            Text("需要網路與登入").foregroundStyle(.secondary)
                        }
                    } header: {
                        ThemeSectionHeader(title: "避難卡位置", systemImage: "mappin.and.ellipse", tone: .accent)
                    } footer: {
                        Text("位置只用於這次計算，伺服器不會保存。")
                    }
                }
                if let failure { ErrorMessageView(failure: failure) }
                if isSaving { ProgressView("正在儲存避難卡") }
            }
            .disabled(isSaving)
            .navigationTitle(saved == nil ? Text("新增避難卡") : Text("編輯避難卡"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { isPresented = false }.disabled(isSaving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("儲存") { Task { await save() } }
                        .disabled(title.isEmpty || isSaving || (saved == nil && (
                            chosenLocation == nil || !model.canUseOnlineFeatures
                        )))
                }
            }
            .interactiveDismissDisabled(isSaving)
            .onDisappear { locationTask?.cancel() }
            .onChange(of: location.authorization) { _, _ in
                if waitingForPermission {
                    waitingForPermission = false
                    chooseCurrentLocation()
                }
            }
            .sheet(isPresented: $showsMap) {
                if model.canUseOnlineFeatures {
                    OfflineCardLocationMap { point in
                        chosenLocation = point
                        failure = nil
                        showsMap = false
                    }
                } else {
                    Text("需要網路與登入").padding()
                }
            }
        }
    }

    private func chooseCurrentLocation() {
        guard model.canUseOnlineFeatures, locationTask == nil else { return }
        failure = nil
        if !location.isAuthorized {
            if location.isDenied {
                failure = DisplayError(NavigationLocation.Issue.waitingForPermission)
            } else {
                waitingForPermission = true
                location.requestPermission()
            }
            return
        }
        locationTask = Task {
            defer { locationTask = nil }
            do {
                chosenLocation = try await location.origin(maxAccuracyM: 30, maxAgeSeconds: 60)
            } catch is CancellationError {
                return
            } catch {
                failure = DisplayError(error)
            }
        }
    }

    private func save() async {
        guard !isSaving else { return }
        let expectedAccount = model.offline.identity
        isSaving = true
        failure = nil
        defer { isSaving = false }
        let point = meetingPoint.trimmingCharacters(in: .whitespacesAndNewlines)
        do {
            if let saved {
                try await model.offline.editCard(saved.id, title: title, meetingPoint: point.isEmpty ? nil : point)
            } else {
                guard let client = model.client, model.canUseOnlineFeatures, let chosenLocation else { return }
                try await model.offline.createCard(
                    at: chosenLocation, title: title, meetingPoint: point.isEmpty ? nil : point, using: client
                )
            }
            isPresented = false
        } catch is CancellationError {
            return
        } catch {
            guard model.offline.identity == expectedAccount else { return }
            model.offline.noteAuthenticationError(error)
            failure = DisplayError(error)
        }
    }
}

private struct OfflineCardLocationMap: View {
    @Environment(\.dismiss) private var dismiss
    // 臺北市大安森林公園，取自 OpenAPI 避難卡範例的地點。
    private static let taipei = CLLocationCoordinate2D(latitude: 25.0333004, longitude: 121.5358429)
    @State private var center: CLLocationCoordinate2D
    @State private var camera: MapCameraPosition
    let select: (Coordinates) -> Void

    init(select: @escaping (Coordinates) -> Void) {
        self.select = select
        _center = State(initialValue: Self.taipei)
        _camera = State(initialValue: .region(MKCoordinateRegion(
            center: Self.taipei, span: MKCoordinateSpan(latitudeDelta: 0.12, longitudeDelta: 0.12)
        )))
    }

    var body: some View {
        NavigationStack {
            MapReader { reader in
                Map(position: $camera)
                    .onMapCameraChange { context in center = context.region.center }
                    .simultaneousGesture(
                        LongPressGesture().sequenced(before: DragGesture(minimumDistance: 0))
                            .onEnded { value in
                                guard case .second(true, let touch?) = value,
                                      let coordinate = reader.convert(touch.startLocation, from: .local)
                                else { return }
                                choose(coordinate)
                            }
                    )
                    .accessibilityLabel("避難卡位置地圖")
                    .overlay {
                        Image(systemName: "plus")
                            .font(.title3.weight(.semibold))
                            .foregroundStyle(Theme.accent)
                            .padding(Theme.Spacing.sm)
                            .background(.regularMaterial, in: Circle())
                            .overlay(Circle().strokeBorder(Theme.Tone.accent.border, lineWidth: 1))
                            .allowsHitTesting(false)
                            .accessibilityHidden(true)
                    }
                    .safeAreaInset(edge: .bottom) {
                        VStack(spacing: Theme.Spacing.sm) {
                            Text("長按地圖以選擇位置")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                            Button {
                                choose(center)
                            } label: {
                                Text("選擇地圖中心")
                                    .font(.headline)
                                    .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
                            }
                            .buttonStyle(.borderedProminent)
                            .controlSize(.large)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(Theme.Spacing.lg)
                        .background(.regularMaterial)
                        .overlay(alignment: .top) { Divider() }
                    }
            }
            .navigationTitle("選擇避難卡位置")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
            }
        }
    }

    private func choose(_ coordinate: CLLocationCoordinate2D) {
        guard CLLocationCoordinate2DIsValid(coordinate) else { return }
        select(Coordinates(lat: coordinate.latitude, lon: coordinate.longitude))
    }
}
