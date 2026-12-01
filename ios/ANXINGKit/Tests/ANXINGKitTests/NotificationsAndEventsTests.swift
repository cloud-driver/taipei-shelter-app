import ANXINGKit
import Foundation
import Testing

@Test func decodesNotificationAndEventAdministrationFixtures() throws {
    let inbox = try model(NotificationPage.self, "notification-page")
    let item = try #require(inbox.items.first)
    #expect(item.data.type == .known(.routeChanged))
    #expect(item.data.reason == .known(.shelterPaused))
    #expect(item.data.routingRevision == "13")
    #expect(item.readAt == nil)
    #expect(item.summary == nil)
    let quakeItem = try #require(inbox.items.first { $0.data.type == .known(.earthquakeReport) })
    #expect(quakeItem.summary?.magnitude == 5.1)
    #expect(quakeItem.summary?.taipeiIntensity == "2")
    let settings = try model(NotificationSettings.self, "notification-settings")
    #expect(settings.emailVerified && !settings.emailRouteChanged && !settings.emailEarthquake)
    #expect(settings.email == "a***@example.com")
    let quakes = try model(EarthquakePage.self, "earthquake-page")
    let quake = try model(Earthquake.self, "earthquake")
    #expect(quakes.syncStatus == .known(.fresh))
    #expect(quakes.items.first?.id == quake.id)
    #expect(quake.intensities.compactMap(\.intensity) == ["4", "2"])
    #expect(quake.intensities.first { $0.county == "臺北市" }?.intensity == "2")
    let event = try model(Event.self, "started-event")
    #expect(event.mode == .known(.real) && event.endsAt == nil)
    #expect(try model(Event.self, "ended-event").endsAt != nil)
    #expect(try model(ShelterOpeningUpdate.self, "shelter-opening-update").shelter.opening?.version == 1)
    #expect(try model(AnnouncementPage.self, "announcement-page").items.count == 1)
    #expect(try model(AdminUserPage.self, "admin-user-page").items.first?.version == 1)
}

@Test func notificationsAndSettingsUseAuthorizedMethodsAndParameters() async throws {
    let script = ReplySequence([
        StubReply(200, try fixture("notification-page")),
        StubReply(204, Data()),
        StubReply(200, try fixture("notification-settings")),
        StubReply(200, try fixture("notification-settings")),
    ])
    let session = try model(Session.self, "session")
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }
    let inbox = try await stub.client.notifications(unreadOnly: true, limit: 50, cursor: "cursor")
    let id = try #require(inbox.items.first?.id)
    try await stub.client.markNotificationsRead([id])
    _ = try await stub.client.notificationSettings()
    let change = try model(NotificationSettingsInput.self, "notification-settings-input")
    _ = try await stub.client.updateNotificationSettings(change)
    let requests = await script.requests
    #expect(requests.map(\.method) == ["GET", "POST", "GET", "PUT"])
    #expect(requests[0].query.contains(.init(name: "unread_only", value: "true")))
    #expect(requests[0].query.contains(.init(name: "cursor", value: "cursor")))
    #expect(requests.map(\.path) == ["/api/v1/me/notifications", "/api/v1/me/notifications/read",
                                     "/api/v1/me/notification-settings", "/api/v1/me/notification-settings"])
    #expect(requests.allSatisfy { $0.authorization == "Bearer \(session.accessToken)" })
    let body = try #require(requests[1].body)
    let json = try #require(JSONSerialization.jsonObject(with: body) as? [String: [String]])
    #expect(json["notification_ids"]?.map { UUID(uuidString: $0) } == [id])
}

@Test func eventWritesCarryStableIdempotencyAndNullableFields() async throws {
    let script = ReplySequence([
        StubReply(201, try fixture("started-event")),
        StubReply(201, try fixture("event-announcement")),
        StubReply(200, try fixture("shelter-opening-update")),
        StubReply(200, try fixture("admin-user")),
        StubReply(200, try fixture("ended-event")),
    ])
    let session = try model(Session.self, "session")
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }
    let id = UUID()
    let started = try await stub.client.startEvent(try model(EventStartInput.self, "event-start-input"), idempotencyKey: id)
    _ = try await stub.client.publishAnnouncement(eventID: started.eventID, try model(AnnouncementInput.self, "announcement-input"), idempotencyKey: id)
    _ = try await stub.client.setShelterOpening("demo-shelter", try model(ShelterOpeningInput.self, "shelter-opening-input"))
    _ = try await stub.client.updateUserAccess(UUID(), try model(AccountAccessInput.self, "account-access-input"))
    _ = try await stub.client.endEvent(started.eventID, try model(EventEndInput.self, "event-end-input"))
    let requests = await script.requests
    #expect(requests.map(\.method) == ["POST", "POST", "PUT", "PATCH", "POST"])
    #expect(requests.prefix(2).allSatisfy { $0.idempotencyKey == id.uuidString.lowercased() })
    let body = try #require(requests[0].body)
    let fields = try #require(JSONSerialization.jsonObject(with: body) as? [String: Any])
    #expect(fields["starts_at"] is NSNull && fields["ends_at"] is NSNull)
    #expect(fields["districts"] == nil)
    let opening = try #require(requests[2].body)
    let openingFields = try #require(JSONSerialization.jsonObject(with: opening) as? [String: Any])
    #expect(openingFields["expected_version"] is NSNull)
}

@Test func readsEarthquakeAnnouncementAndAccountPages() async throws {
    let script = ReplySequence([
        StubReply(200, try fixture("earthquake-page")),
        StubReply(200, try fixture("earthquake")),
        StubReply(200, try fixture("announcement-page")),
        StubReply(200, try fixture("admin-user-page")),
    ])
    let session = try model(Session.self, "session")
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }
    let quakes = try await stub.client.earthquakes(taipeiOnly: true, cursor: "older")
    let earthquakeID = try #require(quakes.items.first?.id)
    let quake = try await stub.client.earthquake(earthquakeID)
    #expect(quake.id == earthquakeID)
    let event = try model(Event.self, "event")
    let announcement = try model(EventAnnouncement.self, "event-announcement")
    _ = try await stub.client.announcements(eventID: event.eventID, announcementID: announcement.id)
    _ = try await stub.client.adminUsers(userID: session.user.userID, role: .member, status: .active)
    let requests = await script.requests
    #expect(requests[0].query.contains(.init(name: "taipei_only", value: "true")))
    #expect(requests[0].query.contains(.init(name: "cursor", value: "older")))
    #expect(requests[1].path == "/api/v1/earthquakes/\(earthquakeID.uuidString.lowercased())")
    #expect(requests[2].query.contains(.init(name: "announcement_id", value: announcement.id.uuidString.lowercased())))
    #expect(requests[3].query.contains(.init(name: "user_id", value: session.user.userID.uuidString.lowercased())))
    #expect(requests[3].query.contains(.init(name: "status", value: "active")))
}
