import CryptoKit
import Foundation

public struct SavedEvacuationCard: Codable, Identifiable, Sendable {
    public let id: UUID
    public let card: EvacuationCard
    public fileprivate(set) var title: String
    public fileprivate(set) var meetingPoint: String?
    public let createdAt: Date
}

public enum OfflineStoreError: Error, Equatable, Sendable {
    case inactiveAccount, cardLimit, cardNotFound
}

public actor OfflineStore {
    public struct Account: Equatable, Sendable {
        fileprivate let directoryName: String

        public init(id: UUID) {
            let digest = SHA256.hash(data: Data(id.uuidString.lowercased().utf8))
            directoryName = digest.prefix(16).map { String(format: "%02x", $0) }.joined()
        }

        fileprivate init?(directoryName: String) {
            guard directoryName.utf8.count == 32,
                  directoryName.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) })
            else { return nil }
            self.directoryName = directoryName
        }
    }

    public struct BundleRecord: Codable, Sendable {
        public let bundle: OfflineBundle
        public let etag: String?
        public let confirmedAt: Date?
    }

    public static let cardLimit = 5

    private let root: URL
    private let defaultsKey: String
    private let files = FileManager.default

    public init(
        applicationSupport: URL = .applicationSupportDirectory,
        defaultsKey: String = "anxing.offline.lastAccount"
    ) {
        root = applicationSupport.appendingPathComponent("offline", isDirectory: true)
        self.defaultsKey = defaultsKey
    }

    public var activeAccount: Account? {
        UserDefaults.standard.string(forKey: defaultsKey).flatMap(Account.init(directoryName:))
    }

    public func activate(account: Account) throws {
        try prepareDirectory(root)
        let directory = directory(for: account)
        for entry in try files.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)
        where entry.lastPathComponent != account.directoryName {
            try files.removeItem(at: entry)
        }
        try prepareDirectory(directory)
        UserDefaults.standard.set(account.directoryName, forKey: defaultsKey)
    }

    public func wipe(account: Account) throws {
        do {
            try files.removeItem(at: directory(for: account))
        } catch CocoaError.fileNoSuchFile {
            // 允許重複清除同一個帳號。
        }
        if activeAccount == account { UserDefaults.standard.removeObject(forKey: defaultsKey) }
    }

    public func loadBundle(account: Account) throws -> BundleRecord? {
        guard activeAccount == account else { return nil }
        return try read(BundleRecord.self, at: fileURL("bundle.json", account))
    }

    public func saveBundle(_ bundle: OfflineBundle, etag: String?, account: Account) throws {
        _ = try saveBundle(.updated(bundle, etag), matching: nil, account: account)
    }

    public func saveBundle(
        _ response: OfflineBundleResult, matching requestedETag: String?, account: Account,
        confirmedAt: Date = .now
    ) throws -> BundleRecord? {
        try requireActive(account)
        let record: BundleRecord
        switch response {
        case let .updated(bundle, etag):
            record = BundleRecord(bundle: bundle, etag: etag, confirmedAt: confirmedAt)
        case .notModified:
            guard let requestedETag, let cached = try loadBundle(account: account),
                  cached.etag == requestedETag else { return nil }
            record = BundleRecord(bundle: cached.bundle, etag: cached.etag, confirmedAt: confirmedAt)
        }
        try write(record, to: fileURL("bundle.json", account))
        return record
    }

    public func loadLatestRoute(account: Account) throws -> Route? {
        guard activeAccount == account else { return nil }
        return try read(Route.self, at: fileURL("latest-route.json", account))
    }

    public func saveLatestRoute(_ route: Route, account: Account) throws {
        try requireActive(account)
        try write(route, to: fileURL("latest-route.json", account))
    }

    public func listCards(account: Account) throws -> [SavedEvacuationCard] {
        guard activeAccount == account else { return [] }
        return try read([SavedEvacuationCard].self, at: fileURL("cards.json", account)) ?? []
    }

    @discardableResult
    public func addCard(
        _ card: EvacuationCard, title: String, meetingPoint: String?, account: Account
    ) throws -> SavedEvacuationCard {
        try requireActive(account)
        var cards = try listCards(account: account)
        guard cards.count < Self.cardLimit else { throw OfflineStoreError.cardLimit }
        let saved = SavedEvacuationCard(
            id: UUID(), card: card, title: title, meetingPoint: meetingPoint, createdAt: Date()
        )
        cards.append(saved)
        try write(cards, to: fileURL("cards.json", account))
        return saved
    }

    public func updateCard(
        _ id: UUID, title: String, meetingPoint: String?, account: Account
    ) throws -> SavedEvacuationCard {
        try requireActive(account)
        var cards = try listCards(account: account)
        guard let index = cards.firstIndex(where: { $0.id == id }) else {
            throw OfflineStoreError.cardNotFound
        }
        cards[index].title = title
        cards[index].meetingPoint = meetingPoint
        try write(cards, to: fileURL("cards.json", account))
        return cards[index]
    }

    public func deleteCard(_ id: UUID, account: Account) throws {
        try requireActive(account)
        var cards = try listCards(account: account)
        cards.removeAll { $0.id == id }
        try write(cards, to: fileURL("cards.json", account))
    }

    public func roadReportIDs(account: Account) throws -> [UUID] {
        guard activeAccount == account else { return [] }
        return try read([UUID].self, at: fileURL("road-reports.json", account)) ?? []
    }

    public func saveRoadReportID(_ id: UUID, account: Account) throws {
        try requireActive(account)
        var ids = try roadReportIDs(account: account)
        guard !ids.contains(id) else { return }
        ids.insert(id, at: 0)
        try write(ids, to: fileURL("road-reports.json", account))
    }

    private func requireActive(_ account: Account) throws {
        guard activeAccount == account else { throw OfflineStoreError.inactiveAccount }
    }

    private func directory(for account: Account) -> URL {
        root.appendingPathComponent(account.directoryName, isDirectory: true)
    }

    private func fileURL(_ filename: String, _ account: Account) -> URL {
        directory(for: account).appendingPathComponent(filename)
    }

    private func prepareDirectory(_ directory: URL) throws {
        try files.createDirectory(at: directory, withIntermediateDirectories: true)
        #if os(iOS)
        try files.setAttributes(
            [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication],
            ofItemAtPath: directory.path
        )
        #endif
        var url = directory
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try url.setResourceValues(values)
    }

    private func read<Value: Decodable>(_ type: Value.Type, at url: URL) throws -> Value? {
        do {
            return try JSONDecoder().decode(type, from: Data(contentsOf: url))
        } catch CocoaError.fileReadNoSuchFile {
            return nil
        } catch is DecodingError {
            return nil
        }
    }

    private func write<Value: Encodable>(_ value: Value, to url: URL) throws {
        var options: Data.WritingOptions = .atomic
        #if os(iOS)
        options.insert(.completeFileProtectionUntilFirstUserAuthentication)
        #endif
        try JSONEncoder().encode(value).write(to: url, options: options)
    }
}
