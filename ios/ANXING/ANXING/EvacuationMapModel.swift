import ANXINGKit
import CoreLocation
import Foundation
import Observation

@MainActor
@Observable
final class EvacuationMapModel {
    let location = NavigationLocation()
    let presence: PresenceModel?
    private(set) var event: Event
    private(set) var shelters: [Shelter]?
    private(set) var state = RouteTracker.State()
    private(set) var manualOrigin: Coordinates?
    private(set) var locationIssue: NavigationLocation.Issue?
    private(set) var catalogError: (any Error)?
    private(set) var isLoading = false
    private(set) var shouldDismiss = false
    var hasOpened = false

    private let client: APIClient?
    private let onEventChanged: ((EvacuationMapModel, Event?) async -> Void)?
    @ObservationIgnored private var tracker: RouteTracker?
    @ObservationIgnored private var isRetired = false
    @ObservationIgnored private var activeSession: UUID?
    @ObservationIgnored private var handledReloadRequest: UUID?
    @ObservationIgnored private var handledExpiredRoute: UUID?
    @ObservationIgnored private var catalogRevision: Int64?
    @ObservationIgnored private var action: Task<Void, Never>?
    private var requestingOrigin = false

    init(
        client: APIClient, event: Event,
        onEventChanged: @escaping (EvacuationMapModel, Event?) async -> Void
    ) {
        self.client = client
        self.event = event
        presence = PresenceModel(client: client, eventID: event.eventID)
        self.onEventChanged = onEventChanged
    }

    #if DEBUG
    init(previewEvent: Event, shelters: [Shelter], route: Route) {
        client = nil
        presence = nil
        onEventChanged = nil
        event = previewEvent
        self.shelters = shelters
        state = RouteTracker.State(
            route: route, origin: route.steps.first?.start, lastUpdated: route.createdAt
        )
    }
    #endif

    var isDrill: Bool { event.mode == .known(.drill) }
    var isBusy: Bool { isLoading || requestingOrigin || state.activity != .idle }
    var canNavigate: Bool { shelters != nil && !isBusy && catalogError == nil && !shouldDismiss }
    var locationMessage: String? {
        if location.isDenied { return String(localized: "定位權限未開啟，請到設定允許使用定位。") }
        if manualOrigin != nil { return nil }
        if location.isAuthorized, locationIssue == .waitingForPermission { return nil }
        return locationIssue?.message
    }

    func setManualOrigin(_ origin: Coordinates) {
        guard isDrill, !isBusy, activeSession != nil else { return }
        manualOrigin = origin
        locationIssue = nil
    }

    func useGPS() {
        guard !isBusy else { return }
        manualOrigin = nil
        locationIssue = nil
    }

    func navigate(to shelterID: String? = nil, replan: Bool = false) {
        guard canNavigate, let tracker, let session = activeSession else { return }
        requestingOrigin = true
        action = Task { [weak self] in
            guard let self else { return }
            defer { finishAction(in: session) }
            let origin = await resolveOrigin(prompt: true)
            guard isActive(session), let origin else { return }
            if replan {
                await tracker.replan(origin: origin)
            } else {
                await tracker.start(origin: origin, destinationShelterID: shelterID)
            }
            guard isActive(session) else { return }
            let latest = await tracker.state
            guard isActive(session) else { return }
            state = latest
        }
    }

    func reload() {
        guard !isBusy, let session = activeSession else { return }
        isLoading = true
        action = Task { [weak self] in
            guard let self else { return }
            defer { finishAction(in: session) }
            await loadNavigation(in: session, reloadEvent: true)
        }
    }

    func refreshNavigation() async {
        guard let session = activeSession, !isLoading else { return }
        await loadNavigation(in: session, reloadEvent: true)
    }

    func refreshRouteAfterCheckIn() async {
        await tracker?.refreshNow()
    }

    func updateCatalog(_ catalog: ShelterCatalog) {
        guard catalog.routingRevision >= (catalogRevision ?? 0) else { return }
        shelters = catalog.items
        catalogRevision = catalog.routingRevision
    }

    func applyCrowdOverride(_ result: CrowdOverride) {
        guard result.routingRevision >= (catalogRevision ?? 0) else { return }
        shelters = shelters?.map { $0.shelterID == result.shelter.shelterID ? result.shelter : $0 }
    }

    func applyOpening(_ result: ShelterOpeningUpdate) {
        guard result.routingRevision >= (catalogRevision ?? 0) else { return }
        shelters = shelters?.map { $0.shelterID == result.shelter.shelterID ? result.shelter : $0 }
    }

    func updateEvent(_ event: Event) async {
        self.event = event
        if !isDrill { manualOrigin = nil }
        await tracker?.updatePollInterval(seconds: event.policy.routePollSeconds)
    }

    func observe() async {
        guard let client, !isRetired, !Task.isCancelled else { return }
        let session = UUID()
        activeSession = session
        if let tracker { await tracker.stop() }
        guard isActive(session) else {
            await pause(session: session)
            return
        }
        if tracker == nil { tracker = makeTracker(client: client, event: event) }

        if shelters == nil {
            await loadNavigation(in: session, reloadEvent: catalogError != nil)
        }

        while isActive(session), !shouldDismiss, let tracker {
            let states = await tracker.states()
            guard isActive(session) else { break }
            await tracker.refreshNow()
            for await update in states {
                guard isActive(session) else { break }
                state = update
                if let error = update.error as? APIError, error.requiresNavigationReload,
                   handledReloadRequest != error.requestID {
                    await loadNavigation(in: session, reloadEvent: true)
                    if isActive(session) { handledReloadRequest = error.requestID }
                } else if let route = update.route, route.status == .known(.expired),
                          handledExpiredRoute != route.routeID {
                    await loadNavigation(in: session, reloadEvent: true)
                    if isActive(session) { handledExpiredRoute = route.routeID }
                } else if let revision = update.route?.routingRevision, let catalogRevision,
                          revision > catalogRevision {
                    await loadNavigation(in: session, reloadEvent: false)
                }
                if shouldDismiss { break }
            }
        }
        await pause(session: session)
    }

    func pause(session: UUID? = nil) async {
        guard let activeSession, session == nil || activeSession == session else { return }
        self.activeSession = nil
        action?.cancel()
        action = nil
        isLoading = false
        requestingOrigin = false
        await tracker?.stop()
    }

    func retire() async {
        isRetired = true
        presence?.retire()
        if activeSession != nil {
            await pause()
        } else {
            await tracker?.stop()
        }
    }

    private func finishAction(in session: UUID) {
        guard activeSession == session else { return }
        requestingOrigin = false
        action = nil
    }

    private func isActive(_ session: UUID) -> Bool {
        activeSession == session && !Task.isCancelled
    }

    private func makeTracker(client: APIClient, event: Event) -> RouteTracker {
        RouteTracker(
            client: client, eventID: event.eventID, routePollSeconds: event.policy.routePollSeconds
        ) { [weak self] in
            await self?.resolveOrigin(prompt: false)
        }
    }

    private func resolveOrigin(prompt: Bool) async -> Coordinates? {
        guard let session = activeSession, isActive(session) else { return nil }
        if isDrill, let manualOrigin { return manualOrigin }
        if location.authorization == .notDetermined, prompt {
            location.requestPermission()
            locationIssue = .waitingForPermission
        }
        guard location.isAuthorized else { return nil }
        do {
            let origin = try await location.origin(policy: event.policy)
            guard isActive(session) else { return nil }
            locationIssue = nil
            return origin
        } catch let issue as NavigationLocation.Issue {
            if isActive(session) { locationIssue = issue }
        } catch {
            // 離開前景時取消定位。
        }
        return nil
    }

    private func loadNavigation(in session: UUID, reloadEvent: Bool) async {
        guard let client, isActive(session) else { return }
        isLoading = true
        catalogError = nil
        defer { if activeSession == session { isLoading = false } }
        do {
            var active = event
            if reloadEvent {
                do {
                    active = try await client.activeEvent()
                } catch let error as APIError where error.code == "NO_ACTIVE_EVENT" {
                    guard isActive(session) else { return }
                    shouldDismiss = true
                    await onEventChanged?(self, nil)
                    return
                }
            }
            guard isActive(session) else { return }
            guard active.eventID == event.eventID else {
                await onEventChanged?(self, active)
                return
            }

            let catalog = try await client.allShelters(eventID: active.eventID)
            guard isActive(session) else { return }
            updateCatalog(catalog)
            await updateEvent(active)
        } catch let error as APIError where error.requiresNavigationReload && !reloadEvent {
            await loadNavigation(in: session, reloadEvent: true)
        } catch {
            if isActive(session) { catalogError = error }
        }
    }
}
