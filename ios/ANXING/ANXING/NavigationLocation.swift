import ANXINGKit
import CoreLocation
import Foundation
import Observation

@MainActor
@Observable
final class NavigationLocation: NSObject, CLLocationManagerDelegate {
    enum Issue: Error, Equatable {
        case waitingForPermission, unavailable, inaccurate, tooOld

        var message: String {
            switch self {
            case .waitingForPermission: String(localized: "請允許定位後再試一次。")
            case .unavailable: String(localized: "目前無法取得定位，請稍後再試。")
            case .inaccurate: String(localized: "定位精確度不足，請移至空曠處再試。")
            case .tooOld: String(localized: "定位資料已過期，請重新取得定位。")
            }
        }
    }

    private struct Fix: Sendable {
        let coordinates: Coordinates
        let horizontalAccuracy: Double
        let timestamp: Date
    }

    private struct Request {
        let manager: CLLocationManager
        let continuation: CheckedContinuation<Fix, any Error>
    }

    private(set) var authorization: CLAuthorizationStatus
    @ObservationIgnored private let authorizationManager: CLLocationManager
    @ObservationIgnored private var pending: Request?

    init(authorizationManager: CLLocationManager = CLLocationManager()) {
        self.authorizationManager = authorizationManager
        authorization = authorizationManager.authorizationStatus
        super.init()
        authorizationManager.delegate = self
    }

    var isAuthorized: Bool {
        authorization == .authorizedWhenInUse || authorization == .authorizedAlways
    }

    var isDenied: Bool {
        authorization == .denied || authorization == .restricted
    }

    func requestPermission() {
        if authorization == .notDetermined { authorizationManager.requestWhenInUseAuthorization() }
    }

    func origin(policy: Policy) async throws -> Coordinates {
        try await origin(maxAccuracyM: policy.gpsMaxAccuracyM, maxAgeSeconds: policy.gpsMaxAgeSeconds)
    }

    func origin(maxAccuracyM: Int, maxAgeSeconds: Int) async throws -> Coordinates {
        let fix = try await sample()
        guard fix.horizontalAccuracy >= 0, fix.horizontalAccuracy <= Double(maxAccuracyM)
        else { throw Issue.inaccurate }
        guard Date().timeIntervalSince(fix.timestamp) <= Double(maxAgeSeconds)
        else { throw Issue.tooOld }
        return fix.coordinates
    }

    func roadFix(policy: Policy) async throws -> GPSFix {
        if authorization == .notDetermined {
            requestPermission()
            throw Issue.waitingForPermission
        }
        let fix = try await sample()
        let gps = GPSFix(location: fix.coordinates, accuracyM: fix.horizontalAccuracy, observedAt: fix.timestamp)
        guard gps.accuracyM > 0, gps.accuracyM <= Double(policy.gpsMaxAccuracyM)
        else { throw Issue.inaccurate }
        guard gps.isUsable(policy: policy) else { throw Issue.tooOld }
        return gps
    }

    func presenceFix() async throws -> GPSFix {
        let fix = try await sample()
        return GPSFix(location: fix.coordinates, accuracyM: fix.horizontalAccuracy, observedAt: fix.timestamp)
    }

    private func sample() async throws -> Fix {
        guard isAuthorized, pending == nil else { throw Issue.unavailable }
        let manager = CLLocationManager()
        let id = ObjectIdentifier(manager)
        let fix: Fix = try await withTaskCancellationHandler {
            try Task.checkCancellation()
            return try await withCheckedThrowingContinuation { continuation in
                pending = Request(manager: manager, continuation: continuation)
                manager.delegate = self
                manager.desiredAccuracy = kCLLocationAccuracyBest
                manager.requestLocation()
            }
        } onCancel: {
            Task { @MainActor [weak self] in self?.finish(id, with: .failure(CancellationError())) }
        }
        try Task.checkCancellation()
        guard (-90...90).contains(fix.coordinates.lat), (-180...180).contains(fix.coordinates.lon)
        else { throw Issue.unavailable }
        return fix
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        let status = manager.authorizationStatus
        let id = ObjectIdentifier(manager)
        Task { @MainActor [weak self] in
            guard let self, id == ObjectIdentifier(authorizationManager) else { return }
            authorization = status
            if isDenied, let pending {
                finish(ObjectIdentifier(pending.manager), with: .failure(Issue.unavailable))
            }
        }
    }

    nonisolated func locationManager(
        _ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]
    ) {
        let id = ObjectIdentifier(manager)
        let fix = locations.last.map {
            Fix(
                coordinates: Coordinates(lat: $0.coordinate.latitude, lon: $0.coordinate.longitude),
                horizontalAccuracy: $0.horizontalAccuracy, timestamp: $0.timestamp
            )
        }
        Task { @MainActor [weak self] in
            self?.finish(id, with: fix.map { .success($0) } ?? .failure(Issue.unavailable))
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: any Error) {
        let id = ObjectIdentifier(manager)
        Task { @MainActor [weak self] in self?.finish(id, with: .failure(Issue.unavailable)) }
    }

    private func finish(_ id: ObjectIdentifier, with result: Result<Fix, any Error>) {
        guard let pending, ObjectIdentifier(pending.manager) == id else { return }
        self.pending = nil
        pending.manager.delegate = nil
        pending.manager.stopUpdatingLocation()
        pending.continuation.resume(with: result)
    }
}

extension GPSFix {
    func isUsable(policy: Policy, now: Date = .now) -> Bool {
        let age = now.timeIntervalSince(observedAt)
        return accuracyM > 0 && accuracyM <= Double(policy.gpsMaxAccuracyM)
            && age >= -60 && age <= Double(policy.gpsMaxAgeSeconds)
    }
}
