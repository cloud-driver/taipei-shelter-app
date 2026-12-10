import Foundation

public enum DemoRealEventBlocker: Equatable, Sendable {
    case activeEvent
    case cwaFirstSyncPending
    case noDemoEarthquake
}

public struct DemoStatus: Codable, Sendable {
    public struct Earthquake: Codable, Sendable {
        public let earthquakeID: UUID
        public let originTime: Date

        enum CodingKeys: String, CodingKey {
            case earthquakeID = "earthquake_id"
            case originTime = "origin_time"
        }
    }

    public struct ActiveEvent: Codable, Sendable {
        public let eventID: UUID
        public let mode: OpenAPIValue<Event.Mode>

        enum CodingKeys: String, CodingKey {
            case eventID = "event_id"
            case mode
        }
    }

    public let enabled: Bool
    public let actors: [DemoActor]
    public let cwaFirstSyncComplete: Bool
    public let latestDemoEarthquake: Earthquake?
    public let activeEvent: ActiveEvent?

    public var realEventBlocker: DemoRealEventBlocker? {
        if activeEvent != nil { return .activeEvent }
        if !cwaFirstSyncComplete { return .cwaFirstSyncPending }
        if latestDemoEarthquake == nil { return .noDemoEarthquake }
        return nil
    }

    enum CodingKeys: String, CodingKey {
        case enabled, actors
        case cwaFirstSyncComplete = "cwa_first_sync_complete"
        case latestDemoEarthquake = "latest_demo_earthquake"
        case activeEvent = "active_event"
    }
}

public struct DemoActor: Codable, Identifiable, Sendable {
    public let label: String
    public let checkedInShelterID: String?
    public var id: String { label }

    enum CodingKeys: String, CodingKey {
        case label
        case checkedInShelterID = "checked_in_shelter_id"
    }
}

public struct DemoEarthquakeResult: Codable, Sendable {
    public let earthquakeID: UUID

    enum CodingKeys: String, CodingKey {
        case earthquakeID = "earthquake_id"
    }
}

public struct DemoRealEventInput: Encodable, Sendable {
    public let earthquakeID: UUID?
    public let districts: [String]?

    public init(earthquakeID: UUID? = nil, districts: [District]? = nil) {
        self.earthquakeID = earthquakeID
        self.districts = districts?.map(\.rawValue)
    }

    enum CodingKeys: String, CodingKey {
        case earthquakeID = "earthquake_id"
        case districts
    }
}

public struct DemoCrowdInput: Encodable, Equatable, Sendable {
    public let shelterID: String
    public let level: Int
    public let count: Int

    public init(shelterID: String, level: Int = 5, count: Int = 3) {
        self.shelterID = shelterID
        self.level = level
        self.count = count
    }

    enum CodingKeys: String, CodingKey {
        case shelterID = "shelter_id"
        case level, count
    }
}

public struct DemoClosureInput: Encodable, Equatable, Sendable {
    public let lat: Double
    public let lon: Double
    public let radiusMeters: Double

    public init(point: Coordinates, radiusMeters: Double = 35) {
        lat = point.lat
        lon = point.lon
        self.radiusMeters = radiusMeters
    }

    enum CodingKeys: String, CodingKey {
        case lat, lon
        case radiusMeters = "radius_m"
    }
}

public struct DemoClosureResult: Codable, Sendable {
    public struct Edge: Codable, Sendable {
        public let edgeID: String
        public let name: String

        enum CodingKeys: String, CodingKey {
            case edgeID = "edge_id"
            case name
        }
    }

    public let edges: [Edge]
    public let count: Int
}

public struct DemoClearClosuresResult: Codable, Sendable {
    public let edgeIDs: [String]
    public let count: Int

    enum CodingKeys: String, CodingKey {
        case edgeIDs = "edge_ids"
        case count
    }
}

public struct DemoResetActorsResult: Codable, Sendable {
    public let actors: [DemoActor]
    public let count: Int
}
