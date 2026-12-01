import ANXINGKit
import Foundation
import Observation

@MainActor
@Observable
final class PresenceModel {
    private struct PendingArrival {
        let routeID: UUID
        let method: PresenceMethod
        let operation: CheckInOperation
    }

    private let client: APIClient
    private let eventID: UUID
    private var pendingArrival: PendingArrival?
    private var change = UUID()
    private var isRetired = false
    @ObservationIgnored private var departureGate: PresenceDepartureGate?

    private(set) var current: CheckIn?
    private(set) var recentDeparture: CheckIn?
    private(set) var occupancy: ShelterOccupancy?
    private(set) var isWriting = false
    private(set) var needsDeparture = false
    private(set) var departurePending = false
    private(set) var failure: DisplayError?

    init(client: APIClient, eventID: UUID) {
        self.client = client
        self.eventID = eventID
    }

    func retire() {
        isRetired = true
        updatePresence(nil)
        recentDeparture = nil
        failure = nil
        pendingArrival = nil
    }

    func allowsDepartureFix(
        _ fix: GPSFix, checkInID: UUID, center: Coordinates, policy: Policy, now: Date
    ) -> Bool {
        guard !isRetired, current?.id == checkInID else { return false }
        return departureGate?.allows(fix, center: center, policy: policy, now: now) ?? false
    }

    func reload() async {
        guard !isRetired, !isWriting else { return }
        let previous = change
        do {
            let result = try await client.currentPresence(eventID: eventID)
            guard !isRetired, change == previous, !isWriting, !Task.isCancelled else { return }
            if !departurePending { failure = nil }
            updatePresence(result.checkIn)
            await loadOccupancy(for: result.checkIn, change: previous)
        } catch {
            guard !isRetired, change == previous, !Task.isCancelled else { return }
            failure = DisplayError(error)
        }
    }

    func arrive(route: Route, fixes: [GPSFix]? = nil) async -> CheckIn? {
        guard !isRetired, !isWriting, route.eventID == eventID, route.status.isPollable else { return nil }
        isWriting = true
        change = UUID()
        failure = nil
        needsDeparture = false
        defer { isWriting = false }

        let method: PresenceMethod = fixes == nil ? .manual : .gps
        do {
            let operation: CheckInOperation
            if let pendingArrival, pendingArrival.routeID == route.routeID, pendingArrival.method == method {
                operation = pendingArrival.operation
            } else {
                operation = try CheckInOperation(CheckInInput(routeID: route.routeID, method: method, fixes: fixes))
                pendingArrival = PendingArrival(routeID: route.routeID, method: method, operation: operation)
            }
            let checkIn = try await client.createCheckIn(operation)
            guard !isRetired else { return nil }
            pendingArrival = nil
            updatePresence(checkIn.status == .known(.present) ? checkIn : nil)
            await loadOccupancy(for: current, change: change)
            return checkIn
        } catch let error as APIError where error.code == "ACTIVE_PRESENCE_EXISTS" {
            guard !isRetired else { return nil }
            pendingArrival = nil
            needsDeparture = true
            failure = DisplayError(error)
            if let result = try? await client.currentPresence(eventID: eventID), !isRetired {
                updatePresence(result.checkIn)
                // 仍顯示先離場提示，直到確認離開。
                needsDeparture = result.checkIn != nil
                await loadOccupancy(for: result.checkIn, change: change)
            }
        } catch {
            guard !isRetired else { return nil }
            if let error = error as? APIError, error.statusCode < 500,
               error.statusCode != 429, error.code != "REQUEST_IN_PROGRESS" {
                pendingArrival = nil
            }
            failure = DisplayError(error)
        }
        return nil
    }

    func depart(_ checkIn: CheckIn, fixes: [GPSFix]? = nil) async {
        guard !isRetired, !isWriting, current?.id == checkIn.id else { return }
        isWriting = true
        change = UUID()
        failure = nil
        defer { isWriting = false }
        do {
            let departed = try await client.depart(
                checkIn.id, DepartureInput(method: fixes == nil ? .manual : .gps, fixes: fixes)
            )
            guard !isRetired else { return }
            recentDeparture = departed
            updatePresence(nil)
        } catch {
            guard !isRetired else { return }
            departurePending = true
            failure = DisplayError(error)
        }
    }

    func rate(_ checkIn: CheckIn, level: Int) async throws -> CheckIn {
        guard !isRetired, checkIn.eventID == eventID else { throw APIClientError.authenticationChanged }
        let rated = try await client.rateCrowd(checkIn.id, RatingInput(level: level))
        if !isRetired { await applyRating(rated) }
        return rated
    }

    func fetchCheckIn(_ id: UUID) async throws -> CheckIn {
        guard !isRetired else { throw APIClientError.authenticationChanged }
        let latest = try await client.checkIn(id)
        if !isRetired { await applyRating(latest) }
        return latest
    }

    private func applyRating(_ checkIn: CheckIn) async {
        if current?.id == checkIn.id {
            if checkIn.status == .known(.present) {
                current = checkIn
                await loadOccupancy(for: checkIn, change: change)
            } else {
                recentDeparture = checkIn
                updatePresence(nil)
            }
        } else if recentDeparture?.id == checkIn.id {
            recentDeparture = checkIn
        }
    }

    private func updatePresence(_ checkIn: CheckIn?) {
        if current?.id != checkIn?.id {
            occupancy = nil
            departureGate = checkIn.map {
                PresenceDepartureGate(checkedInAt: $0.checkedInAt, arrivalMethod: $0.arrivalMethod)
            }
        }
        current = checkIn
        if checkIn == nil {
            needsDeparture = false
            departurePending = false
        }
    }

    private func loadOccupancy(for checkIn: CheckIn?, change expected: UUID) async {
        guard let checkIn else { return }
        let result = try? await client.shelterOccupancy(shelterID: checkIn.shelterID, eventID: eventID)
        guard !isRetired, change == expected, current?.id == checkIn.id, !Task.isCancelled else { return }
        if let result { occupancy = result }
    }
}
