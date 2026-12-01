import ANXINGKit
import MapKit
import SwiftUI

struct RouteReferenceView: View {
    let route: Route
    let offline: Bool

    private var points: [CLLocationCoordinate2D] {
        ((try? route.geometry.points) ?? []).map { .init(latitude: $0.lat, longitude: $0.lon) }
    }

    private var savedGeometry: some View {
        Canvas { context, size in
            let latitudes = points.map(\.latitude)
            let longitudes = points.map(\.longitude)
            guard let minLat = latitudes.min(), let maxLat = latitudes.max(),
                  let minLon = longitudes.min(), let maxLon = longitudes.max() else { return }
            let longitudeScale = cos((minLat + maxLat) * .pi / 360)
            let width = max((maxLon - minLon) * longitudeScale, 0.00001)
            let height = max(maxLat - minLat, 0.00001)
            let margin: CGFloat = Theme.Spacing.lg
            let scale = max(0, min((size.width - margin * 2) / width, (size.height - margin * 2) / height))
            let projected = points.map { point in
                CGPoint(
                    x: size.width / 2 + (point.longitude - (minLon + maxLon) / 2) * longitudeScale * scale,
                    y: size.height / 2 - (point.latitude - (minLat + maxLat) / 2) * scale
                )
            }
            guard let start = projected.first, let destination = projected.last else { return }
            var line = Path()
            line.move(to: start)
            line.addLines(Array(projected.dropFirst()))
            context.stroke(line, with: .color(Theme.accent), style: StrokeStyle(lineWidth: 5, lineCap: .round, lineJoin: .round))
            context.fill(Path(ellipseIn: CGRect(x: start.x - 4, y: start.y - 4, width: 8, height: 8)), with: .color(Theme.accent))
            context.fill(Path(ellipseIn: CGRect(x: destination.x - 6, y: destination.y - 6, width: 12, height: 12)), with: .color(Theme.shelter))
        }
        .background(Color(uiColor: .secondarySystemGroupedBackground))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                if offline {
                    ThemeBanner(tone: .notice, systemImage: "wifi.slash") {
                        Text("離線路線僅供查看，無法確認目前路況或場所狀態。")
                    }
                }
                if points.count > 1 {
                    Group {
                        if offline {
                            savedGeometry
                        } else {
                            Map(interactionModes: [.pan, .zoom]) {
                                MapPolyline(coordinates: points).stroke(Theme.accent, lineWidth: 5)
                                if let destination = points.last { Marker(route.shelterName, coordinate: destination) }
                            }
                        }
                    }
                    .frame(height: 250)
                    .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.md))
                    .accessibilityLabel(Text("路線地圖"))
                    .accessibilityHint(Text("步行指引列在地圖下方"))
                }
                RoutePanel(
                    route: route, state: .init(route: route, lastUpdated: route.createdAt),
                    geometryUnavailable: points.count < 2, canNavigate: false, readOnly: true
                ) { }
                .themeCard()
            }
            .padding(Theme.Spacing.md)
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle(offline ? Text("最近路線") : Text("路線更新"))
        .navigationBarTitleDisplayMode(.inline)
    }
}
