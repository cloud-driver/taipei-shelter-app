import ANXINGKit
import MapKit
import SwiftUI
import UIKit

struct EvacuationMapView: View {
    private struct Selection: Identifiable {
        let id: String
    }

    @Environment(\.openURL) private var openURL
    private let model: EvacuationMapModel
    @State private var camera: MapCameraPosition = .automatic
    @State private var showUnavailable = false
    @State private var mapSelection: String?
    @State private var sheetSelection: Selection?
    @State private var controlsHeight: CGFloat?
    @State private var road = RoadReportDraft()
    @State private var rating: CheckIn?

    private let roadContext: (client: APIClient, offline: OfflineModel)?

    init(model: EvacuationMapModel, client: APIClient, offline: OfflineModel) {
        self.model = model
        roadContext = (client, offline)
    }

    #if DEBUG
    fileprivate init(preview model: EvacuationMapModel) {
        self.model = model
        roadContext = nil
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
        .onAppear { model.hasOpened = true }
        .onChange(of: mapSelection) { _, id in
            if let id { sheetSelection = Selection(id: id) }
        }
        .sheet(item: $sheetSelection, onDismiss: { mapSelection = nil }) { selection in
            shelterSheet(selection)
        }
        .sheet(item: $rating) { checkIn in
            if let presence = model.presence {
                CrowdRatingView(model: presence, checkIn: checkIn)
            }
        }
        .modifier(PresenceSampling(
            location: model.location, presence: model.presence,
            target: presenceTarget, policy: model.event.policy
        ) { target, fixes in
            // 送出後在同一場景切換報到卡，仍需等伺服器確認。
            Task {
                if target.isDeparture, let current = model.presence?.current, current.id == target.id {
                    await model.presence?.depart(current, fixes: fixes)
                } else if let route = model.state.route, route.routeID == target.id {
                    await checkIn(route, fixes: fixes)
                }
            }
        })
        .onChange(of: shelterLocations, initial: true) { _, locations in
            if model.state.route == nil { fit(locations) }
        }
        .onChange(of: model.state.route?.routeID, initial: true) { _, _ in
            guard road.point == nil else { return }
            if !routePoints.isEmpty {
                fit(routePoints + [model.state.origin].compactMap { $0 })
            } else if model.state.route == nil {
                fit(shelterLocations)
            }
        }
        .onChange(of: model.event.graphVersion) { _, _ in road.eventChanged() }
        .onChange(of: road.point) { _, point in
            if let point { fit([point]) }
        }
        .onDisappear { road.close() }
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
                        route.status == .known(.rerouteRequired) ? Color.gray.opacity(0.7) : .blue,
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
            if let point = road.point {
                Marker(
                    String(localized: "回報位置"), systemImage: "exclamationmark.bubble",
                    coordinate: point.mapCoordinate
                )
                .tint(.orange)
            }
            ForEach(road.segments, id: \.edgeID) { segment in
                if let points = try? segment.geometry.points, points.count >= 2 {
                    let isSelected = road.selectedEdgeID == segment.edgeID
                    MapPolyline(coordinates: points.map(\.mapCoordinate))
                        .stroke(isSelected ? Color.orange : .purple.opacity(0.75), lineWidth: isSelected ? 7 : 4)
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
            presenceControls
            if let error = model.state.error,
               !RoutePanel.showsRoadNoRoute(route: model.state.route, error: error) {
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
            if road.isOpen {
                RoadReportControls(draft: road) {
                    findRoads {
                        let fix = try await model.location.roadFix(policy: model.event.policy)
                        return (fix.location, fix)
                    }
                } submit: {
                    guard let (client, offline) = roadContext else { return }
                    road.submit(event: model.event) { operation in
                        try await offline.submitRoadReport(operation, using: client)
                    } refreshEvent: {
                        await model.refreshNavigation()
                    }
                }
            } else if let (_, offline) = roadContext, offline.isReady,
                      !model.shouldDismiss, model.event.endsAt.map({ $0 > .now }) ?? true {
                Button {
                    road.open()
                } label: {
                    Label("回報路況", systemImage: "exclamationmark.bubble")
                }
                .buttonStyle(.bordered)
            }
            if let locationMessage = model.locationMessage {
                Text(locationMessage).font(.subheadline)
            }
            if model.location.isDenied {
                Button("開啟設定") {
                    if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                }
            }
            if model.isDrill && !road.isOpen {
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
            .disabled(!model.canNavigate || road.isOpen)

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

    @ViewBuilder
    private var presenceControls: some View {
        if let presence = model.presence {
            if presence.needsDeparture {
                Text("已在其他場所報到，請先離場。").font(.subheadline)
            }
            if let route = model.state.route, route.status.isPollable,
               route.validUntil > .now, presence.current?.routeID != route.routeID {
                Button("我已抵達") { Task { await checkIn(route) } }
                    .buttonStyle(.borderedProminent)
                    .disabled(presence.isWriting)
                Text("GPS 報到與離場以名冊座標為參考中心。")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            PresenceCard(model: presence) { rating = $0 }
            if let failure = presence.failure, !presence.needsDeparture {
                ErrorMessageView(failure: failure)
            }
        }
    }

    private var presenceTarget: PresenceSampling.Target? {
        guard let presence = model.presence, rating == nil, sheetSelection == nil, !road.isOpen
        else { return nil }
        let activeRoute = model.state.route.flatMap {
            $0.status.isPollable && $0.validUntil > .now ? $0 : nil
        }
        if !presence.needsDeparture, let route = activeRoute, route.routeID != presence.current?.routeID,
           presence.current == nil || presence.current?.shelterID == route.shelterID,
           let center = model.shelters?.first(where: { $0.shelterID == route.shelterID })?.location {
            return .init(id: route.routeID, center: center, isDeparture: false)
        }
        if let current = presence.current,
           let center = model.shelters?.first(where: { $0.shelterID == current.shelterID })?.location {
            return .init(id: current.id, center: center, isDeparture: true)
        }
        return nil
    }

    private func checkIn(_ route: Route, fixes: [GPSFix]? = nil) async {
        guard let checkIn = await model.presence?.arrive(route: route, fixes: fixes) else { return }
        if checkIn.canRate() { rating = checkIn }
        await model.refreshRouteAfterCheckIn()
    }

    private var visibleShelters: [Shelter] {
        (model.shelters ?? []).filter {
            $0.navigationEnabled || $0.crowdStatus == .known(.paused) || showUnavailable
        }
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
                        LabeledContent("擁擠狀態", value: shelter.crowdLabel)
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
                guard (model.isDrill || road.isOpen),
                      case .second(true, let touch?) = value,
                      let coordinate = reader.convert(touch.startLocation, from: .local),
                      CLLocationCoordinate2DIsValid(coordinate)
                else { return }
                let point = Coordinates(lat: coordinate.latitude, lon: coordinate.longitude)
                if road.isOpen {
                    findRoads { (point, nil) }
                } else {
                    model.setManualOrigin(point)
                }
            }
    }

    private func findRoads(_ source: @escaping () async throws -> (Coordinates, GPSFix?)) {
        guard let (client, _) = roadContext else { return }
        road.find(event: model.event, client: client, pointSource: source) {
            await model.refreshNavigation()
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
