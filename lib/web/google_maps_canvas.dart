import 'google_maps_canvas_contract.dart';
import 'google_maps_canvas_stub.dart'
    if (dart.library.js_interop) 'google_maps_canvas_web.dart' as impl;

export 'google_maps_canvas_contract.dart';

GoogleMapsCanvasFactory get googleMapsCanvasBuilder => impl.buildGoogleMapsCanvas;
WebPointerShieldFactory get webPointerShieldBuilder => impl.buildWebPointerShield;
