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
    @State private var road = RoadReportDraft()
    @State private var rating: CheckIn?

    private let isAdmin: Bool
    private let roadContext: (client: APIClient, offline: OfflineModel)?

    init(model: EvacuationMapModel, client: APIClient, offline: OfflineModel, isAdmin: Bool = false) {
        self.model = model
        roadContext = (client, offline)
        self.isAdmin = isAdmin
    }

    #if DEBUG
    fileprivate init(preview model: EvacuationMapModel) {
        self.model = model
        roadContext = nil
        isAdmin = false
    }
    #endif

    var body: some View {
        GeometryReader { layout in
            MapReader { reader in
                map
                    .simultaneousGesture(
                        manualOriginGesture(reader), including: model.isDrill ? .all : .subviews
                    )
                    .safeAreaInset(edge: .bottom, spacing: 0) {
                        MapControlsPanel(availableHeight: layout.size.height) {
                            controls
                        }
                    }
            }
        }
        .navigationTitle("避難地圖")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear { model.hasOpened = true }
        .safeAreaInset(edge: .top, spacing: 0) {
            if model.event.mode == .known(.real) {
                Label("依使用者回報，未經官方查證", systemImage: "info.circle")
                    .font(.footnote.weight(.semibold))
                    .frame(maxWidth: .infinity)
                    .padding(Theme.Spacing.sm)
                    .background(.regularMaterial)
            }
        }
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
                .tint(Theme.accent)
            }
            if let route = model.state.route, let destination = routePoints.last, routePoints.count >= 2 {
                MapPolyline(coordinates: routePoints.map(\.mapCoordinate))
                    .stroke(
                        route.status == .known(.rerouteRequired)
                            ? Theme.unknown.opacity(0.75) : Theme.mapRoute,
                        style: StrokeStyle(
                            lineWidth: 5, lineCap: .round, lineJoin: .round,
                            dash: route.status == .known(.rerouteRequired) ? [7, 6] : []
                        )
                    )
                Marker(
                    String(localized: "抵達位置：\(route.shelterName)"),
                    systemImage: "flag.checkered", coordinate: destination.mapCoordinate
                )
                .tint(Theme.accent)
                if let origin = model.state.origin ?? routePoints.first, origin != model.manualOrigin {
                    Marker(
                        String(localized: "路線起點"),
                        systemImage: "figure.walk", coordinate: origin.mapCoordinate
                    )
                    .tint(Theme.accent)
                }
            }
            if let point = road.point {
                Marker(
                    String(localized: "回報位置"), systemImage: "exclamationmark.bubble",
                    coordinate: point.mapCoordinate
                )
                .tint(Theme.mapNoticeLine)
            }
            ForEach(road.segments, id: \.edgeID) { segment in
                if let points = try? segment.geometry.points, points.count >= 2 {
                    let isSelected = road.selectedEdgeID == segment.edgeID
                    MapPolyline(coordinates: points.map(\.mapCoordinate))
                        .stroke(
                            isSelected ? Theme.mapNoticeLine : Theme.mapCandidateLine.opacity(0.8),
                            lineWidth: isSelected ? 7 : 4
                        )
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
                .padding(Theme.Spacing.sm)
                .background(
                    .regularMaterial,
                    in: RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
                        .strokeBorder(Theme.border.opacity(0.6), lineWidth: 0.75)
                )
                .padding(Theme.Spacing.sm)
                .allowsHitTesting(false)
            }
        }
    }

    private var showsArrivalPrimary: Bool {
        guard let presence = model.presence, let route = model.state.route else { return false }
        return route.status.isPollable && route.validUntil > .now && presence.current?.routeID != route.routeID
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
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
                    .buttonStyle(.bordered)
                    .frame(minHeight: Theme.minTouchTarget)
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
                        .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
                }
                .buttonStyle(.bordered)
            }
            if let locationMessage = model.locationMessage {
                ThemeBanner(tone: .notice, systemImage: "location.slash") {
                    Text(locationMessage).font(.subheadline)
                }
            }
            if model.location.isDenied {
                Button("開啟設定") {
                    if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                }
                .buttonStyle(.bordered)
                .frame(minHeight: Theme.minTouchTarget)
            }
            if model.isDrill && !road.isOpen {
                if model.manualOrigin == nil || (model.state.error as? APIError)?.code == "OUTSIDE_TAIPEI" {
                    Label("長按地圖可選擇演練起點", systemImage: "hand.tap")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
                if model.manualOrigin != nil {
                    VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                        LabeledContent("起點", value: String(localized: "手動起點（演練）"))
                            .font(.subheadline)
                        Button("使用目前定位") { model.useGPS() }
                            .buttonStyle(.bordered)
                            .frame(minHeight: Theme.minTouchTarget)
                            .disabled(model.isBusy)
                    }
                    .themeCard(tone: .accent, padding: Theme.Spacing.sm)
                }
            }
            if showsArrivalPrimary {
                Button {
                    model.navigate()
                } label: {
                    Label("前往最近場所", systemImage: "figure.walk")
                        .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
                }
                .buttonStyle(.bordered)
                .disabled(!model.canNavigate || road.isOpen)
            } else {
                Button {
                    model.navigate()
                } label: {
                    Label("前往最近場所", systemImage: "figure.walk")
                        .font(.headline)
                        .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .disabled(!model.canNavigate || road.isOpen)
            }

            Toggle("顯示不可導航場所", isOn: $showUnavailable)
                .frame(minHeight: Theme.minTouchTarget)
            if showUnavailable, !unmappedShelters.isEmpty {
                DisclosureGroup("缺少座標的場所") {
                    VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                        ForEach(unmappedShelters, id: \.shelterID) { shelter in
                            Button {
                                sheetSelection = Selection(id: shelter.shelterID)
                            } label: {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(shelter.name)
                                        .font(.subheadline.weight(.medium))
                                        .foregroundStyle(.primary)
                                    Text(shelter.navigationLabel)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget, alignment: .leading)
                            }
                            .buttonStyle(.plain)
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
                ThemeBanner(tone: .notice, systemImage: "exclamationmark.triangle") {
                    Text("已在其他場所報到，請先離場。").font(.subheadline)
                }
            }
            if let route = model.state.route, route.status.isPollable,
               route.validUntil > .now, presence.current?.routeID != route.routeID {
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    Button {
                        Task { await checkIn(route) }
                    } label: {
                        Label("我已抵達", systemImage: "checkmark.circle.fill")
                            .font(.headline)
                            .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
                    }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.large)
                    .disabled(presence.isWriting)
                    Text("GPS 報到與離場以名冊座標為參考中心。")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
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
                    VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                            Text(shelter.name)
                                .font(.title2.bold())
                                .accessibilityAddTraits(.isHeader)
                            ViewThatFits(in: .horizontal) {
                                HStack(spacing: Theme.Spacing.sm) {
                                    ThemeStatusChip(
                                        text: shelter.kindLabel,
                                        systemImage: shelter.kindSymbol,
                                        tone: shelter.kindTone
                                    )
                                    ThemeStatusChip(
                                        text: shelter.navigationLabel,
                                        systemImage: shelter.navigationSymbol,
                                        tone: shelter.navigationTone
                                    )
                                }
                                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                                    ThemeStatusChip(
                                        text: shelter.kindLabel,
                                        systemImage: shelter.kindSymbol,
                                        tone: shelter.kindTone
                                    )
                                    ThemeStatusChip(
                                        text: shelter.navigationLabel,
                                        systemImage: shelter.navigationSymbol,
                                        tone: shelter.navigationTone
                                    )
                                }
                            }
                        }

                        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                            Label {
                                Text(shelter.entranceLabel)
                            } icon: {
                                Image(systemName: "door.left.hand.open")
                                    .foregroundStyle(shelter.entranceTone.foreground)
                                    .accessibilityHidden(true)
                            }
                            .font(.subheadline)
                            Divider()
                            LabeledContent("擁擠狀態") {
                                ThemeStatusChip(
                                    text: shelter.crowdLabel,
                                    systemImage: shelter.crowdSymbol,
                                    tone: shelter.crowdTone
                                )
                            }
                            .font(.subheadline)
                        }
                        .themeCard()

                        if let opening = shelter.opening {
                            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                                LabeledContent("公告來源", value: opening.basisSource)
                                LabeledContent("公告發布時間") { Text(opening.basisPublishedAt, format: .dateTime) }
                                if let url = opening.basisURL { Link("查看開設依據", destination: url) }
                            }
                            .themeCard()
                        }
                        if isAdmin, let client = roadContext?.client {
                            NavigationLink {
                                CrowdOverrideView(client: client, event: model.event, shelter: shelter) { saved in
                                    model.applyCrowdOverride(saved)
                                    await model.refreshNavigation()
                                }
                            } label: {
                                Label("擁擠設定", systemImage: "slider.horizontal.3")
                                    .frame(minHeight: Theme.minTouchTarget)
                            }
                            if shelter.kind == .known(.shelter) {
                                NavigationLink {
                                    ShelterOpeningAdminView(client: client, eventID: model.event.eventID, shelter: shelter) { saved in
                                        model.applyOpening(saved)
                                    }
                                } label: {
                                    Label("場所開設狀態", systemImage: "building.2.crop.circle")
                                        .frame(minHeight: Theme.minTouchTarget)
                                }
                            }
                        }

                        if shelter.navigationEnabled {
                            Button {
                                model.navigate(to: shelter.shelterID)
                                sheetSelection = nil
                            } label: {
                                Label("導航到此", systemImage: "figure.walk")
                                    .font(.headline)
                                    .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
                            }
                            .buttonStyle(.borderedProminent)
                            .controlSize(.large)
                            .disabled(!model.canNavigate)
                        } else {
                            ThemeBanner(tone: shelter.navigationTone, systemImage: shelter.navigationSymbol) {
                                Text(shelter.navigationLabel)
                                    .font(.subheadline)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(Theme.Spacing.lg)
                } else {
                    Text("場所資料已更新。").padding()
                }
            }
            .background(Color(uiColor: .systemGroupedBackground))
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

private struct MapControlsPanel<Content: View>: View {
    private enum Detent: Int, CaseIterable {
        case collapsed, medium, large

        var fraction: CGFloat {
            switch self {
            case .collapsed: 0.30
            case .medium: 0.52
            case .large: 0.85
            }
        }

        var title: LocalizedStringKey {
            switch self {
            case .collapsed: "收合"
            case .medium: "中等"
            case .large: "展開"
            }
        }
    }

    let availableHeight: CGFloat
    @ViewBuilder let content: Content

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var detent: Detent = .medium
    @State private var expanding = true
    @State private var contentHeight: CGFloat?
    @GestureState private var dragTranslation: CGFloat?

    var body: some View {
        VStack(spacing: 0) {
            grabber
            ScrollView {
                content
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Theme.Spacing.lg)
                    .padding(.top, Theme.Spacing.xs)
                    .padding(.bottom, Theme.Spacing.lg)
                    .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) {
                        contentHeight = $0
                    }
            }
            .frame(height: visibleControlsHeight)
            .scrollBounceBehavior(.basedOnSize)
            .animation(resizeAnimation, value: dragTranslation == nil)
            .animation(resizeAnimation, value: detent)
        }
        .background(.regularMaterial)
        .overlay(alignment: .top) {
            Divider()
                .allowsHitTesting(false)
                .accessibilityHidden(true)
        }
    }

    private var grabber: some View {
        Capsule()
            .fill(Theme.unknown)
            .frame(width: 36, height: 4)
            .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
            .contentShape(Rectangle())
            .gesture(resizeGesture.exclusively(before: TapGesture().onEnded { cycleDetent() }))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("調整面板高度")
            .accessibilityValue(detent.title)
            .accessibilityAdjustableAction { direction in
                switch direction {
                case .increment: adjustDetent(by: 1)
                case .decrement: adjustDetent(by: -1)
                @unknown default: break
                }
            }
    }

    private var resizeGesture: some Gesture {
        DragGesture(minimumDistance: 8, coordinateSpace: .global)
            .updating($dragTranslation) { value, translation, transaction in
                transaction.animation = nil
                translation = value.translation.height
            }
            .onEnded { value in
                let predictedHeight = controlsHeight(at: detent) - value.predictedEndTranslation.height
                let candidates = [detent] + Detent.allCases.filter { $0 != detent }
                if let nearest = candidates.min(by: {
                    abs(controlsHeight(at: $0) - predictedHeight) < abs(controlsHeight(at: $1) - predictedHeight)
                }) {
                    select(nearest)
                }
            }
    }

    private var visibleControlsHeight: CGFloat {
        let proposedHeight = controlsHeight(at: detent) - (dragTranslation ?? 0)
        return min(max(proposedHeight, controlsHeight(at: .collapsed)), controlsHeight(at: .large))
    }

    private var resizeAnimation: Animation? {
        reduceMotion || dragTranslation != nil ? nil : .snappy
    }

    private func controlsHeight(at detent: Detent) -> CGFloat {
        let limit = max(0, availableHeight * detent.fraction - Theme.minTouchTarget)
        return min(contentHeight ?? limit, limit)
    }

    private func cycleDetent() {
        adjustDetent(by: expanding ? 1 : -1)
    }

    private func adjustDetent(by offset: Int) {
        if let next = Detent(rawValue: detent.rawValue + offset) {
            select(next)
        }
    }

    private func select(_ next: Detent) {
        detent = next
        if next == .collapsed || next == .large {
            expanding = next == .collapsed
        }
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
        if isPausedOrClosed {
            return crowdStatus == .known(.paused) || navigationDisabledReason == .known(.crowdPaused)
                ? "pause.circle" : "nosign"
        }
        guard navigationEnabled else { return "nosign" }
        return kindSymbol
    }

    var markerColor: Color {
        if isPausedOrClosed { return Theme.danger }
        guard navigationEnabled else { return Theme.unknown }
        return kindTone.foreground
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
