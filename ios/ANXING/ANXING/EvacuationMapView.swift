import ANXINGKit
import MapKit
import SwiftUI
import UIKit

struct EvacuationMapView: View {
    private struct Selection: Identifiable {
        let id: String
    }

    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var model: EvacuationMapModel
    @State private var camera: MapCameraPosition = .automatic
    @State private var showUnavailable = false
    @State private var mapSelection: String?
    @State private var sheetSelection: Selection?
    @State private var controlsHeight: CGFloat?

    private let onEventInactive: () -> Void

    init(client: APIClient, event: Event, onEventInactive: @escaping () -> Void) {
        _model = State(initialValue: EvacuationMapModel(client: client, event: event))
        self.onEventInactive = onEventInactive
    }

    #if DEBUG
    fileprivate init(preview model: EvacuationMapModel) {
        _model = State(initialValue: model)
        onEventInactive = {}
    }
    #endif

    var body: some View {
        GeometryReader { layout in
            let panelHeightLimit = layout.size.height * 0.52
            MapReader { reader in
                map
                    .simultaneousGesture(
                        manualOriginGesture(reader), including: model.isDrill ? .all : .subviews
                    )
                    .safeAreaInset(edge: .bottom, spacing: 0) {
                        ScrollView {
                            controls
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding()
                                .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) {
                                    controlsHeight = $0
                                }
                        }
                        .frame(height: min(controlsHeight ?? panelHeightLimit, panelHeightLimit))
                        .scrollBounceBehavior(.basedOnSize)
                        .background(.regularMaterial)
                    }
            }
        }
        .navigationTitle("避難地圖")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: scenePhase) {
            if scenePhase == .active {
                await model.observe()
            } else {
                await model.pause()
            }
        }
        .onChange(of: model.shouldDismiss) { _, inactive in
            if inactive {
                dismiss()
                onEventInactive()
            }
        }
        .onChange(of: mapSelection) { _, id in
            if let id { sheetSelection = Selection(id: id) }
        }
        .sheet(item: $sheetSelection, onDismiss: { mapSelection = nil }) { selection in
            shelterSheet(selection)
        }
        .onChange(of: shelterLocations, initial: true) { _, locations in
            if model.state.route == nil { fit(locations) }
        }
        .onChange(of: model.state.route?.routeID, initial: true) { _, _ in
            if !routePoints.isEmpty {
                fit(routePoints + [model.state.origin].compactMap { $0 })
            } else if model.state.route == nil {
                fit(shelterLocations)
            }
        }
    }

    private var map: some View {
        Map(position: $camera, selection: $mapSelection) {
            ForEach(visibleShelters, id: \.shelterID) { shelter in
                if let coordinates = shelter.displayLocation {
                    Marker(
                        shelter.markerTitle, systemImage: shelter.markerSymbol,
                        coordinate: coordinates.mapCoordinate
                    )
                    .tint(shelter.markerColor)
                    .tag(shelter.shelterID)
                }
            }
            if model.location.isAuthorized { UserAnnotation() }
            if let origin = model.manualOrigin {
                Marker(
                    String(localized: "手動起點（演練）"),
                    systemImage: "hand.tap", coordinate: origin.mapCoordinate
                )
                .tint(.purple)
            }
            if let route = model.state.route, let destination = routePoints.last, routePoints.count >= 2 {
                MapPolyline(coordinates: routePoints.map(\.mapCoordinate))
                    .stroke(
                        route.status == .known(.rerouteRequired) ? Color.gray : .blue,
                        style: StrokeStyle(
                            lineWidth: 5, lineCap: .round, lineJoin: .round,
                            dash: route.status == .known(.rerouteRequired) ? [7, 6] : []
                        )
                    )
                Marker(
                    String(localized: "抵達位置：\(route.shelterName)"),
                    systemImage: "flag.checkered", coordinate: destination.mapCoordinate
                )
                .tint(.indigo)
                if let origin = model.state.origin ?? routePoints.first, origin != model.manualOrigin {
                    Marker(
                        String(localized: "路線起點"),
                        systemImage: "figure.walk", coordinate: origin.mapCoordinate
                    )
                    .tint(.indigo)
                }
            }
        }
        .mapControls {
            if model.location.isAuthorized { MapUserLocationButton() }
        }
        .overlay(alignment: .topLeading) {
            if let route = model.state.route, routePoints.count >= 2 {
                VStack(alignment: .leading, spacing: 2) {
                    Text("路線資料").font(.caption.bold())
                    Text(route.attribution).font(.caption)
                }
                .accessibilityElement(children: .combine)
                .padding(8)
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 8))
                .padding(8)
                .allowsHitTesting(false)
            }
        }
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let route = model.state.route {
                RoutePanel(
                    route: route, state: model.state, geometryUnavailable: routePoints.count < 2,
                    canNavigate: model.canNavigate
                ) {
                    model.navigate(replan: true)
                }
            }
            if let error = model.state.error {
                ErrorMessageView(failure: DisplayError(error))
            }
            if let error = model.catalogError {
                ErrorMessageView(failure: DisplayError(error))
                Button("重新整理場所") { model.reload() }
                    .disabled(model.isBusy)
            } else if model.isLoading {
                ProgressView("正在載入場所")
            } else if model.isBusy, model.state.activity != .rerouting {
                ProgressView("正在規劃路線")
            }
            if let locationMessage = model.locationMessage {
                Text(locationMessage).font(.subheadline)
            }
            if model.location.isDenied {
                Button("開啟設定") {
                    if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                }
            }
            if model.isDrill {
                if model.manualOrigin == nil || (model.state.error as? APIError)?.code == "OUTSIDE_TAIPEI" {
                    Text("長按地圖可選擇演練起點").font(.subheadline).foregroundStyle(.secondary)
                }
                if model.manualOrigin != nil {
                    LabeledContent("起點", value: String(localized: "手動起點（演練）"))
                    Button("使用目前定位") { model.useGPS() }.disabled(model.isBusy)
                }
            }
            Button {
                model.navigate()
            } label: {
                Label("前往最近場所", systemImage: "figure.walk")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .disabled(!model.canNavigate)

            Toggle("顯示不可導航場所", isOn: $showUnavailable)
            if showUnavailable, !unmappedShelters.isEmpty {
                DisclosureGroup("缺少座標的場所") {
                    ForEach(unmappedShelters, id: \.shelterID) { shelter in
                        Button {
                            sheetSelection = Selection(id: shelter.shelterID)
                        } label: {
                            VStack(alignment: .leading) {
                                Text(shelter.name)
                                Text(shelter.navigationLabel).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }
        }
    }

    private var visibleShelters: [Shelter] {
        (model.shelters ?? []).filter { $0.navigationEnabled || showUnavailable }
    }

    private var unmappedShelters: [Shelter] {
        visibleShelters.filter { !$0.navigationEnabled && $0.displayLocation == nil }
    }

    private var shelterLocations: [Coordinates] {
        (model.shelters ?? []).compactMap(\.displayLocation)
    }

    private var routePoints: [Coordinates] {
        guard let route = model.state.route, route.status.isPollable else { return [] }
        return (try? route.geometry.points) ?? []
    }

    private func shelterSheet(_ selection: Selection) -> some View {
        NavigationStack {
            ScrollView {
                if let shelter = model.shelters?.first(where: { $0.shelterID == selection.id }) {
                    VStack(alignment: .leading, spacing: 12) {
                        Text(shelter.name).font(.title2.bold())
                        Text(shelter.kindLabel)
                        Text(shelter.entranceLabel)
                        if shelter.navigationEnabled {
                            Button("導航到此") {
                                model.navigate(to: shelter.shelterID)
                                sheetSelection = nil
                            }
                            .buttonStyle(.borderedProminent)
                            .disabled(!model.canNavigate)
                        } else {
                            Text(shelter.navigationLabel)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding()
                } else {
                    Text("場所資料已更新。").padding()
                }
            }
            .navigationTitle("場所資訊")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("關閉") { sheetSelection = nil }
                }
            }
        }
        .presentationDetents([.medium, .large])
    }

    private func manualOriginGesture(_ reader: MapProxy) -> some Gesture {
        LongPressGesture()
            .sequenced(before: DragGesture(minimumDistance: 0))
            .onEnded { value in
                guard model.isDrill,
                      case .second(true, let touch?) = value,
                      let coordinate = reader.convert(touch.startLocation, from: .local),
                      CLLocationCoordinate2DIsValid(coordinate)
                else { return }
                model.setManualOrigin(Coordinates(lat: coordinate.latitude, lon: coordinate.longitude))
            }
    }

    private func fit(_ coordinates: [Coordinates]) {
        guard let first = coordinates.first else {
            camera = .automatic
            return
        }
        let padding = 150 * MKMapPointsPerMeterAtLatitude(first.lat)
        let rect = coordinates.reduce(MKMapRect.null) { rect, coordinate in
            let point = MKMapPoint(coordinate.mapCoordinate)
            return rect.union(MKMapRect(x: point.x, y: point.y, width: 1, height: 1))
        }
        camera = .rect(rect.insetBy(dx: -padding, dy: -padding))
    }
}

private extension Coordinates {
    var mapCoordinate: CLLocationCoordinate2D { .init(latitude: lat, longitude: lon) }
}

private extension Shelter {
    var displayLocation: Coordinates? {
        // 優先標示現場查核的入口，否則使用名冊位置。
        let point = entrance?.verification == .known(.fieldVerified) ? entrance?.location : location
        guard let point, CLLocationCoordinate2DIsValid(point.mapCoordinate) else { return nil }
        return point
    }

    var markerTitle: String {
        let label = navigationEnabled ? kindLabel : navigationLabel
        return String(localized: "\(name)（\(label)）")
    }

    var markerSymbol: String {
        guard navigationEnabled else { return "nosign" }
        switch kind {
        case .known(.refuge): return "tree"
        case .known(.shelter): return "building.2"
        case .unknown: return "mappin"
        }
    }

    var markerColor: Color {
        guard navigationEnabled else { return .gray }
        return kind == .known(.refuge) ? .green : .teal
    }
}

#if DEBUG
#Preview("演練避難地圖") {
    NavigationStack {
        if let event = previewFixture(Event.self, "event"),
           let page = previewFixture(ShelterPage.self, "shelter-page"),
           let route = previewFixture(Route.self, "route") {
            EvacuationMapView(preview: EvacuationMapModel(
                previewEvent: event, shelters: page.items, route: route
            ))
        } else {
            Text("無法讀取 OpenAPI 預覽範例")
        }
    }
}
#endif
