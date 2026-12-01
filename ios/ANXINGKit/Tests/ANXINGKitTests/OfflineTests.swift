import ANXINGKit
import Foundation
import Testing

@Test func decodesOfflineContractFixtures() throws {
    let bundle = try model(OfflineBundle.self, "offline-bundle")
    #expect(bundle.bundleVersion == "bundle-20270201-1")
    #expect(bundle.destinations.map(\.kind) == [.known(.refuge), .known(.shelter)])
    #expect(bundle.destinations.first?.entrance == nil)
    #expect(bundle.destinations.first?.address == nil)
    #expect(bundle.contacts.map(\.number) == ["119", "110"])
    #expect(!bundle.guidance.duringShaking.isEmpty)

    let input = try model(EvacuationCardInput.self, "evacuation-card-input")
    #expect(input.location == Coordinates(lat: 25.0262, lon: 121.5434))
    let card = try model(EvacuationCard.self, "evacuation-card")
    #expect(card.graphVersion == "osm-20270215")
    #expect(card.originSnapM == 16)
    #expect(card.refuge.first?.minutesSlow == 35)
    #expect(card.shelter.first?.entranceVerified == false)
}

@Test func requestsOfflineETagAndAcceptsNotModified() async throws {
    let etag = "\"bundle-20270201-1\""
    let script = ReplySequence([
        StubReply(200, try fixture("offline-bundle"), headers: ["ETag": etag]),
        StubReply(304, Data()),
    ])
    let session = try model(Session.self, "session")
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }
    let temporary = TemporaryOfflineStore()
    defer { temporary.cleanUp() }
    let store = temporary.store
    let account = OfflineStore.Account(id: UUID())
    try await store.activate(account: account)
    let download = Date(timeIntervalSince1970: 1_800_000_000)
    let confirmation = download.addingTimeInterval(60)

    let first = try await stub.client.offlineBundle()
    guard case let .updated(bundle, savedETag) = first else {
        Issue.record("預期收到離線資料包")
        return
    }
    #expect(bundle.bundleVersion == "bundle-20270201-1")
    #expect(savedETag == etag)
    let downloaded = try await store.saveBundle(first, matching: nil, account: account, confirmedAt: download)
    #expect(downloaded?.confirmedAt == download)
    let reopened = temporary.store
    #expect(try await reopened.loadBundle(account: account)?.confirmedAt == download)

    let second = try await stub.client.offlineBundle(etag: savedETag)
    guard case .notModified = second else {
        Issue.record("預期收到 304")
        return
    }
    let confirmed = try await reopened.saveBundle(
        second, matching: savedETag, account: account, confirmedAt: confirmation
    )
    #expect(confirmed?.confirmedAt == confirmation)
    #expect(confirmed?.bundle.generatedAt == bundle.generatedAt)
    let reloaded = try await temporary.store.loadBundle(account: account)
    #expect(reloaded?.confirmedAt == confirmation)
    #expect(reloaded?.bundle.bundleVersion == bundle.bundleVersion)
    #expect(reloaded?.etag == etag)
    let requests = await script.requests
    #expect(requests.map(\.path) == Array(repeating: "/api/v1/offline-bundle", count: 2))
    #expect(requests.map(\.ifNoneMatch) == [nil, etag])
    #expect(requests.allSatisfy { $0.authorization == "Bearer \(session.accessToken)" })
}

@Test func createsEvacuationCardWithLocationOnly() async throws {
    let script = ReplySequence([StubReply(200, try fixture("evacuation-card"))])
    let session = try model(Session.self, "session")
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }
    let input = try model(EvacuationCardInput.self, "evacuation-card-input")
    let card = try await stub.client.createEvacuationCard(lat: input.location.lat, lon: input.location.lon)
    #expect(card.catalogVersion == "shelters-20270201")
    let request = try #require(await script.requests.first)
    #expect(request.path == "/api/v1/evacuation-cards")
    #expect(request.method == "POST")
    #expect(request.authorization == "Bearer \(session.accessToken)")
    let body = try #require(request.body)
    let fields = try #require(JSONSerialization.jsonObject(with: body) as? [String: Any])
    #expect(Set(fields.keys) == ["location"])
    let sent = try ANXINGJSON.decoder().decode(EvacuationCardInput.self, from: body)
    #expect(sent.location == input.location)
}

private struct TemporaryOfflineStore {
    let directory = URL.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
    let key = "anxing.offline.test.\(UUID().uuidString)"

    var store: OfflineStore { OfflineStore(applicationSupport: directory, defaultsKey: key) }

    func accountDirectories() throws -> [URL] {
        try FileManager.default.contentsOfDirectory(
            at: directory.appendingPathComponent("offline", isDirectory: true),
            includingPropertiesForKeys: nil
        )
    }

    func cleanUp() {
        try? FileManager.default.removeItem(at: directory)
        UserDefaults.standard.removeObject(forKey: key)
    }
}

@Test func legacyOfflineBundleLoadsWithoutConfirmationTime() async throws {
    let temporary = TemporaryOfflineStore()
    defer { temporary.cleanUp() }
    let store = temporary.store
    let account = OfflineStore.Account(id: UUID())
    let bundle = try model(OfflineBundle.self, "offline-bundle")
    try await store.activate(account: account)
    let etag = "\"cached\""
    try await store.saveBundle(bundle, etag: etag, account: account)
    let directory = try #require(try temporary.accountDirectories().first)
    let file = directory.appendingPathComponent("bundle.json")
    var legacy = try #require(try JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String: Any])
    legacy.removeValue(forKey: "confirmedAt")
    try JSONSerialization.data(withJSONObject: legacy).write(to: file)

    let record = try #require(try await store.loadBundle(account: account))
    #expect(record.bundle.bundleVersion == bundle.bundleVersion)
    #expect(record.confirmedAt == nil)
    let stale = try await store.saveBundle(.notModified, matching: "\"stale\"", account: account)
    #expect(stale == nil)
    #expect(try await store.loadBundle(account: account)?.confirmedAt == nil)
}

@Test func offlineStoreRoundTripsAcrossInstancesAndWipes() async throws {
    let temporary = TemporaryOfflineStore()
    defer { temporary.cleanUp() }
    let store = temporary.store
    let rawID = UUID()
    let account = OfflineStore.Account(id: rawID)
    let bundle = try model(OfflineBundle.self, "offline-bundle")
    let card = try model(EvacuationCard.self, "evacuation-card")
    try await store.activate(account: account)
    try await store.saveBundle(bundle, etag: "\"cached\"", account: account)
    let saved = try await store.addCard(card, title: "住家", meetingPoint: "公園", account: account)

    let marker = try #require(UserDefaults.standard.string(forKey: temporary.key))
    #expect(marker.count == 32)
    #expect(!marker.contains(rawID.uuidString.lowercased()))
    let reopened = temporary.store
    #expect(await reopened.activeAccount == account)
    let record = try #require(try await reopened.loadBundle(account: account))
    #expect(record.bundle.bundleVersion == bundle.bundleVersion)
    #expect(record.etag == "\"cached\"")
    let cards = try await reopened.listCards(account: account)
    #expect(cards.map(\.id) == [saved.id])
    #expect(cards.first?.createdAt == saved.createdAt)
    #expect(cards.first?.title == "住家")
    #expect(cards.first?.meetingPoint == "公園")
    #expect(cards.first?.card.graphVersion == card.graphVersion)

    let updated = try await store.updateCard(saved.id, title: "學校", meetingPoint: nil, account: account)
    #expect(updated.title == "學校")
    #expect(updated.meetingPoint == nil)
    #expect(updated.createdAt == saved.createdAt)
    try await store.deleteCard(saved.id, account: account)
    #expect(try await store.listCards(account: account).isEmpty)
    try await store.wipe(account: account)
    try await store.wipe(account: account)
    #expect(await store.activeAccount == nil)
    #expect(try temporary.accountDirectories().isEmpty)
}

@Test func offlineStoreSwitchRemovesPreviousAccountAndRejectsStaleWrites() async throws {
    let temporary = TemporaryOfflineStore()
    defer { temporary.cleanUp() }
    let store = temporary.store
    let first = OfflineStore.Account(id: UUID())
    let second = OfflineStore.Account(id: UUID())
    let bundle = try model(OfflineBundle.self, "offline-bundle")
    let card = try model(EvacuationCard.self, "evacuation-card")
    try await store.activate(account: first)
    try await store.saveBundle(bundle, etag: nil, account: first)
    try await store.addCard(card, title: "住家", meetingPoint: nil, account: first)
    let previous = try #require(try temporary.accountDirectories().first)
    #expect(try await store.loadBundle(account: second) == nil)
    #expect(try await store.listCards(account: second).isEmpty)

    try await store.activate(account: second)
    #expect(!FileManager.default.fileExists(atPath: previous.path))
    #expect(try await store.loadBundle(account: first) == nil)
    #expect(try await store.listCards(account: first).isEmpty)
    #expect(try await store.loadBundle(account: second) == nil)
    await #expect(throws: OfflineStoreError.inactiveAccount) {
        try await store.saveBundle(bundle, etag: nil, account: first)
    }
}

@Test func offlineStoreCapsCardsAndTreatsCorruptFilesAsEmpty() async throws {
    let temporary = TemporaryOfflineStore()
    defer { temporary.cleanUp() }
    let store = temporary.store
    let account = OfflineStore.Account(id: UUID())
    let card = try model(EvacuationCard.self, "evacuation-card")
    try await store.activate(account: account)
    for index in 0..<OfflineStore.cardLimit {
        try await store.addCard(card, title: "卡片 \(index)", meetingPoint: nil, account: account)
    }
    await #expect(throws: OfflineStoreError.cardLimit) {
        try await store.addCard(card, title: "超出上限", meetingPoint: nil, account: account)
    }
    #expect(try await store.listCards(account: account).count == OfflineStore.cardLimit)

    let directory = try #require(try temporary.accountDirectories().first)
    for filename in ["bundle.json", "cards.json"] {
        try Data("{broken".utf8).write(to: directory.appendingPathComponent(filename))
    }
    #expect(try await store.loadBundle(account: account) == nil)
    #expect(try await store.listCards(account: account).isEmpty)
}

@Test func latestRouteKeepsGeometryAndIsRemovedWhenAccountChangesOrLogsOut() async throws {
    let temporary = TemporaryOfflineStore()
    defer { temporary.cleanUp() }
    let store = temporary.store
    let first = OfflineStore.Account(id: UUID())
    let second = OfflineStore.Account(id: UUID())
    let route = try model(Route.self, "route")
    try await store.activate(account: first)
    try await store.saveLatestRoute(route, account: first)
    let read = try #require(try await temporary.store.loadLatestRoute(account: first))
    #expect(read.shelterName == route.shelterName)
    #expect(read.geometry.coordinates == route.geometry.coordinates)
    #expect(read.steps.map(\.edgeIDs) == route.steps.map(\.edgeIDs))
    try await store.activate(account: second)
    #expect(try await store.loadLatestRoute(account: first) == nil)
    #expect(try await store.loadLatestRoute(account: second) == nil)
    try await store.saveLatestRoute(route, account: second)
    try await store.wipe(account: second)
    #expect(try await store.loadLatestRoute(account: second) == nil)
    #expect(try temporary.accountDirectories().isEmpty)
}
