require 'fileutils'
require 'json'
require 'yaml'

root = File.expand_path('../../..', __dir__)
spec = YAML.safe_load(File.read(File.join(root, 'docs/api/anxing-openapi-v0.4.yaml')))
paths = spec.fetch('paths')
response = lambda do |path, method, status|
  paths.fetch(path).fetch(method).fetch('responses').fetch(status)
       .fetch('content').fetch('application/json').fetch('example')
end
request = lambda do |path, method = 'post'|
  paths.fetch(path).fetch(method).fetch('requestBody')
       .fetch('content').fetch('application/json').fetch('example')
end
error = lambda do |status|
  spec.fetch('components').fetch('responses').fetch("HTTP#{status}")
      .fetch('content').fetch('application/json').fetch('example')
end

fixtures = {
  'health' => response.call('/health', 'get', '200'),
  'google-login' => request.call('/auth/google'),
  'session' => response.call('/auth/google', 'post', '200'),
  'refresh-request' => request.call('/auth/refresh'),
  'refreshed-session' => response.call('/auth/refresh', 'post', '200'),
  'user' => response.call('/me', 'get', '200'),
  'event' => response.call('/events/active', 'get', '200'),
  'shelter-page' => response.call('/shelters', 'get', '200'),
  'shelter-opening' => response.call('/admin/shelters/{shelter_id}/opening', 'put', '200')
                               .fetch('shelter').fetch('opening'),
  'route-input' => request.call('/routes'),
  'created-route' => response.call('/routes', 'post', '201'),
  'route' => response.call('/routes/{route_id}', 'get', '200'),
  'check-in-input' => request.call('/check-ins'),
  'check-in' => response.call('/check-ins', 'post', '201'),
  'existing-check-in' => response.call('/check-ins/{check_in_id}', 'get', '200'),
  'current-presence' => response.call('/me/presence', 'get', '200'),
  'departure-input' => request.call('/check-ins/{check_in_id}/departure', 'put'),
  'departed-check-in' => response.call('/check-ins/{check_in_id}/departure', 'put', '200'),
  'rating-input' => request.call('/check-ins/{check_in_id}/crowd-rating', 'put'),
  'rated-check-in' => response.call('/check-ins/{check_in_id}/crowd-rating', 'put', '200'),
  'shelter-occupancy' => response.call('/shelters/{shelter_id}/occupancy', 'get', '200'),
  'crowd-override-input' => request.call('/admin/shelters/{shelter_id}/crowd-override', 'patch'),
  'crowd-override' => response.call('/admin/shelters/{shelter_id}/crowd-override', 'patch', '200'),
  'offline-bundle' => response.call('/offline-bundle', 'get', '200'),
  'evacuation-card-input' => request.call('/evacuation-cards'),
  'evacuation-card' => response.call('/evacuation-cards', 'post', '200'),
  'road-segments' => response.call('/road-segments/nearby', 'get', '200'),
  'road-segment-detail' => response.call('/road-segments/{edge_id}', 'get', '200'),
  'road-report-input' => request.call('/road-reports'),
  'road-report' => response.call('/road-reports', 'post', '201'),
  'road-traffic' => response.call('/road-segments/{edge_id}/traffic', 'get', '200'),
  'admin-road-report-page' => response.call('/admin/road-reports', 'get', '200'),
  'admin-road-report' => response.call('/admin/road-reports/{report_id}', 'patch', '200'),
  'road-review-input' => request.call('/admin/road-reports/{report_id}', 'patch'),
  'notification-page' => response.call('/me/notifications', 'get', '200'),
  'notification-read' => request.call('/me/notifications/read'),
  'notification-settings' => response.call('/me/notification-settings', 'get', '200'),
  'notification-settings-input' => request.call('/me/notification-settings', 'put'),
  'earthquake-page' => response.call('/earthquakes', 'get', '200'),
  'earthquake' => response.call('/earthquakes/{earthquake_id}', 'get', '200'),
  'event-start-input' => request.call('/admin/events'),
  'started-event' => response.call('/admin/events', 'post', '201'),
  'event-end-input' => request.call('/admin/events/{event_id}/end'),
  'ended-event' => response.call('/admin/events/{event_id}/end', 'post', '200'),
  'announcement-page' => response.call('/events/{event_id}/announcements', 'get', '200'),
  'announcement-input' => request.call('/admin/events/{event_id}/announcements'),
  'event-announcement' => response.call('/admin/events/{event_id}/announcements', 'post', '201'),
  'shelter-opening-input' => request.call('/admin/shelters/{shelter_id}/opening', 'put'),
  'shelter-opening-update' => response.call('/admin/shelters/{shelter_id}/opening', 'put', '200'),
  'admin-user-page' => response.call('/admin/users', 'get', '200'),
  'account-access-input' => request.call('/admin/users/{user_id}/access', 'patch'),
  'admin-user' => response.call('/admin/users/{user_id}/access', 'patch', '200'),
  'unauthorized' => error.call('401'),
  'not-found' => error.call('404'),
}

directories = [
  'ios/ANXINGKit/Tests/ANXINGKitTests/Fixtures',
  'ios/ANXING/ANXING/Preview Content/Fixtures',
]
directories.each do |path|
  directory = File.join(root, path)
  FileUtils.mkdir_p(directory)
  fixtures.each do |name, example|
    File.write(File.join(directory, "#{name}.json"), JSON.pretty_generate(example) + "\n")
  end
end
