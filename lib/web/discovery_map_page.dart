import 'package:flutter/material.dart';

import 'life_discovery_map_view.dart';

const _activityQueryKeys = <String>{
  'keyword',
  'quick',
  'region',
  'city',
  'district',
  'category',
  'fee_kind',
  'verification_status',
  'starts_from',
  'saved_only',
};

const _foodQueryKeys = <String>{
  'keyword',
  'city',
  'district',
  'food_category',
  'offer_type',
};

/// Dedicated full-screen exploration map page for mobile and desktop.
class DiscoveryMapPage extends StatelessWidget {
  const DiscoveryMapPage({
    super.key,
    this.initialLayers = const {'activities', 'food_discounts'},
    this.initialActivityParams = const {},
    this.initialFoodParams = const {},
  });

  factory DiscoveryMapPage.fromQueryParameters(Map<String, String> params) {
    final rawLayer = (params['layer'] ?? '').trim();
    final layers = <String>{};
    if (rawLayer == 'all' || rawLayer.isEmpty) {
      layers.addAll(const ['activities', 'food_discounts']);
    } else {
      for (final part in rawLayer.split(',')) {
        final trimmed = part.trim();
        if (trimmed == 'activities' || trimmed == 'food_discounts') {
          layers.add(trimmed);
        }
      }
      if (layers.isEmpty) {
        layers.addAll(const ['activities', 'food_discounts']);
      }
    }

    final activityParams = <String, String>{};
    final foodParams = <String, String>{};
    for (final entry in params.entries) {
      final value = entry.value.trim();
      if (value.isEmpty) continue;
      if (_activityQueryKeys.contains(entry.key)) {
        activityParams[entry.key] = value;
      }
      if (_foodQueryKeys.contains(entry.key)) {
        foodParams[entry.key] = value;
      }
    }

    return DiscoveryMapPage(
      initialLayers: layers,
      initialActivityParams: activityParams,
      initialFoodParams: foodParams,
    );
  }

  final Set<String> initialLayers;
  final Map<String, String> initialActivityParams;
  final Map<String, String> initialFoodParams;

  @override
  Widget build(BuildContext context) {
    final normalizedLayers = initialLayers.isEmpty
        ? const {'activities', 'food_discounts'}
        : initialLayers;
    return Scaffold(
      body: LifeDiscoveryMapView(
        initialLayer: normalizedLayers.first,
        initialLayers: normalizedLayers,
        activityParams: initialActivityParams,
        foodParams: initialFoodParams,
      ),
    );
  }
}
