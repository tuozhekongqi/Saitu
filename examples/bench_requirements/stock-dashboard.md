Implement an HTML dashboard and JSON service on a single Python HTTP server. GET / displays lang=en, responsive
viewport, title and sole H1 "Stock dashboard", with no forms or labels. Render the current stock count in the document.
GET /api/stock returns {"stock": integer}, initially zero. POST /api/stock accepts {"delta": integer},
adds delta and returns 200 plus current stock, or 409 plus unchanged stock if this would create negative stock.
State is fresh per process. Content type text/html for the dashboard and application/json for the API.
