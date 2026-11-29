{
  "format": "vektale-scene",
  "version": 1,
  "id": "example-bounce",
  "name": "Bouncing dot",
  "canvas": {"width": 640, "height": 360, "fps": 24, "duration": 2},
  "layers": [
    {
      "id": "main",
      "name": "Main",
      "visible": true,
      "locked": false,
      "objects": [
        {
          "id": "dot",
          "type": "ellipse",
          "transform": {"x": 100, "y": 180},
          "width": 40,
          "height": 40,
          "fill": "#45A3FF",
          "keyframes": [
            {"time": 0, "property": "x", "value": 100},
            {"time": 2, "property": "x", "value": 540, "easing": "easeInOut"}
          ]
        }
      ]
    }
  ]
}
