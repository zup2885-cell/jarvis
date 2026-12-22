import MapKit
import Foundation
// usage: trip search <词> [lat lon] | trip route <lat1> <lon1> <lat2> <lon2> <car|transit|walk> [arriveEpoch]
setvbuf(stdout, nil, _IONBF, 0)
let a = CommandLine.arguments
func out(_ o: Any) -> Never { let d = try! JSONSerialization.data(withJSONObject: o); FileHandle.standardOutput.write(d); exit(0) }
func num(_ i: Int) -> Double { a.count > i ? Double(a[i]) ?? 0 : 0 }
guard a.count > 2 else { out(["error": "usage"]) }
if a[1] == "near" {       // trip near <词> <lat> <lon> <radius m>
  let q = MKLocalSearch.Request(); q.naturalLanguageQuery = a[2]; let me = CLLocation(latitude: num(3), longitude: num(4)), r = max(300, num(5))
  q.region = MKCoordinateRegion(center: me.coordinate, latitudinalMeters: r * 2, longitudinalMeters: r * 2); q.resultTypes = .pointOfInterest
  MKLocalSearch(request: q).start { x, e in
    if let e = e { out(["error": "\((e as NSError).domain) \((e as NSError).code)"]) }
    out(["items": (x?.mapItems ?? []).map { m -> [String: Any] in
      ["name": m.name ?? "", "address": m.placemark.title ?? "", "lat": m.placemark.coordinate.latitude, "lon": m.placemark.coordinate.longitude, "phone": m.phoneNumber ?? "", "kind": m.pointOfInterestCategory?.rawValue ?? "", "meters": Int(me.distance(from: CLLocation(latitude: m.placemark.coordinate.latitude, longitude: m.placemark.coordinate.longitude)))] }])
  }
} else if a[1] == "search" {
  let q = MKLocalSearch.Request(); q.naturalLanguageQuery = a[2]
  if a.count > 4, a[3] != "-AppleLanguages" { q.region = MKCoordinateRegion(center: .init(latitude: num(3), longitude: num(4)), latitudinalMeters: 60000, longitudinalMeters: 60000) }
  else { q.region = MKCoordinateRegion(center: .init(latitude: 33, longitude: 110), latitudinalMeters: 3000000, longitudinalMeters: 3600000) }
  MKLocalSearch(request: q).start { r, e in
    if let e = e { out(["error": "\((e as NSError).domain) \((e as NSError).code)"]) }
    out(["items": (r?.mapItems ?? []).prefix(5).map { m -> [String: Any] in
      ["name": m.name ?? "", "address": m.placemark.title ?? "", "city": m.placemark.locality ?? "", "country": m.placemark.isoCountryCode ?? "", "lat": m.placemark.coordinate.latitude, "lon": m.placemark.coordinate.longitude] }])
  }
} else {
  let q = MKDirections.Request()
  q.source = MKMapItem(placemark: .init(coordinate: .init(latitude: num(2), longitude: num(3))))
  q.destination = MKMapItem(placemark: .init(coordinate: .init(latitude: num(4), longitude: num(5))))
  let mode = a.count > 6 ? a[6] : "car"
  q.transportType = mode == "walk" ? .walking : mode == "transit" ? .transit : .automobile
  if a.count > 7, num(7) > 0 { q.arrivalDate = Date(timeIntervalSince1970: num(7)) }
  let d = MKDirections(request: q)
  if mode == "transit" { d.calculateETA { r, e in
    guard let r = r else { out(["error": "\(((e as NSError?)?.code) ?? -1)"]) }
    out(["seconds": r.expectedTravelTime, "meters": r.distance]) } }
  else { d.calculate { r, e in
    guard let x = r?.routes.first else { out(["error": "\(((e as NSError?)?.domain) ?? "") \(((e as NSError?)?.code) ?? -1)"]) }
    let n = x.polyline.pointCount; var c = [CLLocationCoordinate2D](repeating: .init(), count: n); x.polyline.getCoordinates(&c, range: NSRange(location: 0, length: n))
    let step = max(1, n / 240)
    out(["seconds": x.expectedTravelTime, "meters": x.distance, "name": x.name, "notes": x.advisoryNotices, "line": c.enumerated().filter { $0.offset % step == 0 || $0.offset == n - 1 }.map { [$0.element.latitude, $0.element.longitude] }, "steps": x.steps.map { ["text": $0.instructions, "meters": $0.distance] as [String: Any] }]) } }
}
DispatchQueue.main.asyncAfter(deadline: .now() + 12) { out(["error": "timeout"]) }
RunLoop.main.run()
