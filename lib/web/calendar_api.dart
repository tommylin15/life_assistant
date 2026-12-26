import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api_client.dart';

/// Keep calendar credentials and requests behind the FastAPI boundary.
/// The facade also allows UI tests to use an in-memory calendar.
abstract class CalendarApi {
  Future<Map<String, dynamic>> status();
  Future<List<Map<String, dynamic>>> events(DateTime from, DateTime until);
  Future<Map<String, dynamic>> create(Map<String, dynamic> body);
  Future<Map<String, dynamic>> update(String id, Map<String, dynamic> body);
  Future<void> deleteConfirmed(String id);
  String authorizationUrl();
}

/// Optional zero-OAuth Google/Apple ICS sync interface implemented by the
/// production Life Calendar client.
abstract class LifeCalendarSyncApi implements CalendarApi {
  Future<Map<String, dynamic>> syncSettings();
  Future<Map<String, dynamic>> rotateFeed();
  Future<Map<String, dynamic>> revokeFeed();
  Future<Map<String, dynamic>> updateExternalIcal(String? url);
}

class HttpCalendarApi implements CalendarApi, LifeCalendarSyncApi {
  HttpCalendarApi(this.client);
  final ApiClient client;

  @override
  Future<Map<String, dynamic>> status() async {
    final sync = await client.getLifeCalendarSync();
    return {
      'connected': true,
      'life_calendar': true,
      'granted_services': const ['calendar'],
      'google_connected': sync['google_connected'] == true,
      'feed_enabled': sync['feed_enabled'] == true,
      'feed_url': sync['feed_url'],
      'external_ical_url': sync['external_ical_url'],
    };
  }

  @override
  Future<List<Map<String, dynamic>>> events(DateTime from, DateTime until) async {
    final result = await client.getLifeCalendarEvents(
      timeMin: from,
      timeMax: until,
      includeGoogle: true,
    );
    return (result['events'] as List<dynamic>? ?? const [])
        .cast<Map<String, dynamic>>();
  }

  @override
  Future<Map<String, dynamic>> create(Map<String, dynamic> body) =>
      client.createLifeCalendarEvent(body);

  @override
  Future<Map<String, dynamic>> update(String id, Map<String, dynamic> body) {
    if (id.startsWith('gcal:')) {
      final cleaned = Map<String, dynamic>.of(body)..remove('recurrence');
      return client.updateCalendarEvent(id.substring(5), cleaned);
    }
    return client.updateLifeCalendarEvent(id, body);
  }

  @override
  Future<void> deleteConfirmed(String id) {
    if (id.startsWith('gcal:')) {
      return client.deleteCalendarEventConfirmed(id.substring(5));
    }
    return client.deleteLifeCalendarEvent(id);
  }

  @override
  String authorizationUrl() => client.googleAuthorizationUrl('calendar');

  @override
  Future<Map<String, dynamic>> syncSettings() => client.getLifeCalendarSync();

  @override
  Future<Map<String, dynamic>> rotateFeed() => client.rotateLifeCalendarFeed();

  @override
  Future<Map<String, dynamic>> revokeFeed() => client.revokeLifeCalendarFeed();

  @override
  Future<Map<String, dynamic>> updateExternalIcal(String? url) =>
      client.updateLifeCalendarExternalIcal(url);
}

final calendarApiProvider = Provider<CalendarApi>(
  (ref) => HttpCalendarApi(ref.read(apiClientProvider)),
);
