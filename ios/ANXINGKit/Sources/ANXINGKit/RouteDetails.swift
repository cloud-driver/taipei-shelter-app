import Foundation

public enum RouteGeometryError: Error, Sendable, Equatable {
    case invalidPoint(Int)
}

extension LineString {
    public var points: [Coordinates] {
        get throws {
            try coordinates.enumerated().map { index, point in
                guard point.count == 2,
                      (-180...180).contains(point[0]), (-90...90).contains(point[1])
                else { throw RouteGeometryError.invalidPoint(index) }
                return Coordinates(lat: point[1], lon: point[0])
            }
        }
    }
}

extension Route {
    public var estimatedArrival: Date { createdAt.addingTimeInterval(Double(durationSeconds)) }
}

extension Route.Status {
    public var isTerminal: Bool {
        switch self {
        case .active, .rerouteRequired: false
        case .superseded, .completed, .expired: true
        }
    }
}

extension OpenAPIValue where Known == Route.Status {
    public var isTerminal: Bool {
        switch self {
        case .known(let status): status.isTerminal
        case .unknown: true
        }
    }

    public var isPollable: Bool { !isTerminal }
}

public struct ShelterCatalog: Sendable {
    public enum LoadError: Error, Sendable, Equatable {
        case pageLimitExceeded
    }

    public let items: [Shelter]
    public let routingRevision: Int64
}

extension APIClient {
    public func allShelters(eventID: UUID) async throws -> ShelterCatalog {
        var items: [Shelter] = []
        var cursor: String?
        for _ in 0..<20 {
            let page = try await shelters(eventID: eventID, limit: 100, cursor: cursor)
            try Task.checkCancellation()
            items.append(contentsOf: page.items)
            guard let nextCursor = page.nextCursor else {
                return ShelterCatalog(items: items, routingRevision: page.routingRevision)
            }
            cursor = nextCursor
        }
        throw ShelterCatalog.LoadError.pageLimitExceeded
    }
}
