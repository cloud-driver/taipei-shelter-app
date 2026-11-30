import Foundation
import Security

public protocol TokenStore: Sendable {
    func load() throws -> Session?
    func save(_ session: Session) throws
    func clear() throws
}

/// 鎖保護唯一的可變狀態，讓測試能在不同行為者之間共用此儲存。
public final class InMemoryTokenStore: TokenStore, @unchecked Sendable {
    private let lock = NSLock()
    private var session: Session?

    public init(_ session: Session? = nil) {
        self.session = session
    }

    public func load() -> Session? {
        lock.withLock { session }
    }

    public func save(_ session: Session) {
        lock.withLock { self.session = session }
    }

    public func clear() {
        lock.withLock { session = nil }
    }
}

public struct KeychainStoreError: Swift.Error, Sendable {
    public let status: OSStatus
}

public struct KeychainTokenStore: TokenStore {
    private let service: String
    private let account: String

    public init(service: String, account: String = "session") {
        self.service = service
        self.account = account
    }

    private var query: [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        #if os(macOS)
        query[kSecUseDataProtectionKeychain as String] = true
        #endif
        return query
    }

    public func load() throws -> Session? {
        var query = self.query
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess else { throw KeychainStoreError(status: status) }
        guard let data = result as? Data else { throw KeychainStoreError(status: errSecDecode) }
        return try ANXINGJSON.decoder().decode(Session.self, from: data)
    }

    public func save(_ session: Session) throws {
        let data = try ANXINGJSON.encoder().encode(session)
        let attributes: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            let item = query.merging(attributes) { _, value in value }
            let added = SecItemAdd(item as CFDictionary, nil)
            if added == errSecDuplicateItem {
                let updated = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
                guard updated == errSecSuccess else { throw KeychainStoreError(status: updated) }
            } else if added != errSecSuccess {
                throw KeychainStoreError(status: added)
            }
        } else if status != errSecSuccess {
            throw KeychainStoreError(status: status)
        }
    }

    public func clear() throws {
        let status = SecItemDelete(query as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw KeychainStoreError(status: status)
        }
    }
}

public protocol DeviceIDStore: Sendable {
    /// 以原子方式讀取有效的安裝 UUID，或建立並保存一個新的小寫 UUID。
    func loadOrCreate(_ create: () -> String) -> String
}

public struct UserDefaultsDeviceIDStore: DeviceIDStore {
    private static let lock = NSLock()
    private let key: String

    public init(key: String = "anxing.deviceID") {
        self.key = key
    }

    public func loadOrCreate(_ create: () -> String) -> String {
        Self.lock.withLock {
            let defaults = UserDefaults.standard
            if let stored = defaults.string(forKey: key), UUID(uuidString: stored) != nil {
                return stored
            }
            let value = create()
            defaults.set(value, forKey: key)
            return value
        }
    }
}

public struct DeviceIDProvider: Sendable {
    private let store: any DeviceIDStore

    public init(store: any DeviceIDStore = UserDefaultsDeviceIDStore()) {
        self.store = store
    }

    public func deviceID() -> UUID {
        let stored = store.loadOrCreate { UUID().uuidString.lowercased() }
        guard let id = UUID(uuidString: stored) else {
            preconditionFailure("DeviceIDStore.loadOrCreate 必須回傳有效的安裝 UUID")
        }
        return id
    }
}
