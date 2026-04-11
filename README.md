# PyOD Anomaly Detection Service

A Flask-based REST API service for detecting anomalies in time-series data using PyOD (Python Outlier Detection) library. This service now includes support for fetching data directly from Elasticsearch.

## Features

- **Multiple Anomaly Detection Models**: iforest, LOF, OCSVM
- **Elasticsearch Integration**: Query data directly from Elasticsearch indices
- **RESTful API**: Easy-to-use HTTP endpoints
- **Flexible Configuration**: Support for custom field mappings and Elasticsearch configurations
- **Real-time Detection**: Process data on-demand

## Installation

1. Clone the repository:
```bash
git clone <repository-url>
cd pyod-as-a-service
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

3. Start the service:
```bash
python app.py
```

The service will be available at `http://localhost:5000`

## API Endpoints

### 1. Detect Anomalies from Provided Data

**Endpoint**: `POST /detect`

**Description**: Detect anomalies in data provided directly in the request body.

**Request Format**:
```json
{
    "data": [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [100.0, 200.0, 300.0]],
    "model": "iforest",
    "contamination": 0.1
}
```

**Parameters**:
- `data` (required): 2D array of numerical values
- `model` (optional): Anomaly detection model ('iforest', 'lof', 'ocsvm'). Defaults to 'iforest'
- `contamination` (optional): Expected proportion of anomalies. Defaults to 0.1

### 2. Detect Anomalies from Elasticsearch

**Endpoint**: `POST /detect-from-es`

**Description**: This endpoint supports two modes:
1. **Direct Data Mode** (Recommended for n8n): Pass pre-fetched data directly
2. **Query Mode**: Let the API query Elasticsearch directly

#### Direct Data Mode (Recommended for n8n)

**Description**: Pass data directly from n8n or other sources. This is the recommended approach when using n8n.

**Request Format** (with field_mapping):
```json
{
    "data": [
        {"cpu": 45.2, "memory": 78.5, "network": 1024},
        {"cpu": 50.1, "memory": 80.2, "network": 1100},
        {"cpu": 95.8, "memory": 92.1, "network": 5000}
    ],
    "field_mapping": {
        "cpu_usage": "cpu",
        "memory_usage": "memory",
        "network_io": "network"
    },
    "model": "iforest",
    "contamination": 0.1
}
```

**Request Format** (auto-detect numeric fields - no field_mapping):
```json
{
    "data": [
        {"cpu": 45.2, "memory": 78.5, "network": 1024, "timestamp": "2023-10-04T10:30:00Z"},
        {"cpu": 50.1, "memory": 80.2, "network": 1100, "timestamp": "2023-10-04T10:31:00Z"},
        {"cpu": 95.8, "memory": 92.1, "network": 5000, "timestamp": "2023-10-04T10:32:00Z"}
    ],
    "model": "iforest",
    "contamination": 0.1
}
```

When `field_mapping` is not provided, the API automatically:
1. Samples the first 10 items in the data
2. Identifies fields containing numeric values
3. Skips common non-numeric fields (timestamp, _id, etc.)
4. Extracts numeric fields from all items
5. Performs anomaly detection on the extracted data

#### Query Mode

**Description**: Let the API query Elasticsearch directly.

**Request Format**:
```json
{
    "es_config": {
        "hosts": ["http://localhost:9200"],
        "username": "elastic",
        "password": "password"
    },
    "es_query": {
        "index": "server-metrics",
        "query": {
            "range": {
                "timestamp": {
                    "gte": "now-1h"
                }
            }
        },
        "size": 1000
    },
    "field_mapping": {
        "cpu_usage": "cpu",
        "memory_usage": "memory",
        "network_io": "network"
    },
    "model": "iforest",
    "contamination": 0.1
}
```

**Parameters**:

#### es_config (optional)
- `hosts`: Array of Elasticsearch host URLs. Defaults to `['http://localhost:9200']`
- `username`: Username for basic authentication (optional)
- `password`: Password for basic authentication (optional)
- `timeout`: Connection timeout in seconds. Defaults to 30

#### es_query (required)
- `index`: Elasticsearch index name (required)
- `query`: Elasticsearch query DSL (optional)
- `size`: Maximum number of documents to fetch. Defaults to 10000
- `sort`: Sort specification (optional)

#### field_mapping (required for Query Mode)
Map your feature names to Elasticsearch field paths:
- Keys: Feature names for anomaly detection
- Values: Elasticsearch field paths (supports nested paths like "metrics.cpu")

#### model and contamination
Same as the `/detect` endpoint.

### 3. Get Available Models

**Endpoint**: `GET /models`

**Description**: Get list of available anomaly detection models.

### 4. Health Check

**Endpoint**: `GET /health`

**Description**: Check if the service is running.

### 5. API Documentation

**Endpoint**: `GET /`

**Description**: Get complete API documentation with examples.

## n8n Integration

This service is designed to work seamlessly with n8n workflows. Here's how to integrate it:

### n8n Workflow Setup

1. **HTTP Request Node**: Configure to call your PyOD API endpoint
2. **Method**: POST
3. **URL**: `http://your-pyod-api:5000/detect-from-es`
4. **Body**: JSON with your data and field mapping

### Example n8n JSON Body

```json
{
  "data": [
    {"cpu": 45.2, "memory": 78.5, "network": 1024},
    {"cpu": 50.1, "memory": 80.2, "network": 1100},
    {"cpu": 95.8, "memory": 92.1, "network": 5000}
  ],
  "field_mapping": {
    "cpu_usage": "cpu",
    "memory_usage": "memory",
    "network_io": "network"
  },
  "model": "iforest",
  "contamination": 0.1
}
```

### Using Elasticsearch Data in n8n

1. Use n8n's **Elasticsearch Node** to query your data
2. Transform the response to extract the fields you need
3. Pass the transformed data to the PyOD API

### Example n8n Workflow

```
Elasticsearch Node (Query) → Function Node (Transform) → HTTP Request Node (PyOD API) → Process Results
```

### Sample Transformation Function

```javascript
// In n8n Function Node
const esData = items[0].json.hits.hits;
const data = esData.map(hit => ({
  cpu: hit._source.system?.cpu?.usage || hit._source.cpu,
  memory: hit._source.system?.memory?.usage || hit._source.memory,
  network: hit._source.system?.network?.bytes || hit._source.network
}));

return [{
  json: {
    data: data,
    field_mapping: {
      cpu_usage: "cpu",
      memory_usage: "memory",
      network_io: "network"
    },
    model: "iforest",
    contamination: 0.1
  }
}];
```

## Usage Examples

### Example 1: Server Metrics Anomaly Detection

Detect anomalies in server metrics from Elasticsearch:

```bash
curl -X POST http://localhost:5000/detect-from-es \
  -H "Content-Type: application/json" \
  -d '{
    "es_query": {
      "index": "server-metrics",
      "query": {
        "range": {
          "timestamp": {
            "gte": "now-24h"
          }
        }
      },
      "size": 1000
    },
    "field_mapping": {
      "cpu_usage": "system.cpu.usage",
      "memory_usage": "system.memory.usage",
      "disk_io": "system.disk.io",
      "network_bytes": "system.network.bytes"
    },
    "model": "iforest",
    "contamination": 0.05
  }'
```

### Example 2: Job Execution Duration Anomalies

Detect anomalies in job execution times:

```bash
curl -X POST http://localhost:5000/detect-from-es \
  -H "Content-Type: application/json" \
  -d '{
    "es_query": {
      "index": "job-executions",
      "query": {
        "bool": {
          "must": [
            {"term": {"status": "completed"}},
            {"range": {"duration_ms": {"gte": 1000}}}
          ]
        }
      },
      "size": 5000
    },
    "field_mapping": {
      "execution_time": "duration_ms",
      "memory_peak": "memory_peak_mb",
      "cpu_cores": "cpu_cores_used"
    },
    "model": "lof",
    "contamination": 0.1
  }'
```

### Example 3: Audit Log Anomaly Detection

Detect unusual patterns in audit logs:

```bash
curl -X POST http://localhost:5000/detect-from-es \
  -H "Content-Type: application/json" \
  -d '{
    "es_query": {
      "index": "audit-logs",
      "query": {
        "range": {
          "timestamp": {
            "gte": "now-7d"
          }
        }
      },
      "size": 10000
    },
    "field_mapping": {
      "request_count": "request_count",
      "error_rate": "error_rate",
      "response_time": "avg_response_time"
    },
    "model": "ocsvm",
    "contamination": 0.02
  }'
```

### Example 4: Kubernetes Node Metrics (Auto-Detection)

Detect anomalies in Kubernetes node metrics without specifying field mapping:

```bash
curl -X POST http://localhost:5000/detect-from-es \
  -H "Content-Type: application/json" \
  -d '{
    "data": [
      {
        "_id": "doc1",
        "kubernetes": {
          "node": {
            "memory": {"usage": {"bytes": 4228915200}, "rss": {"bytes": 1351462912}},
            "cpu": {"usage": {"nanocores": 816642725}},
            "fs": {"used": {"bytes": 12498964480}, "available": {"bytes": 16121110528}},
            "network": {"tx": {"bytes": 1217575786}, "rx": {"bytes": 2307967625}}
          }
        },
        "@timestamp": "2026-04-10T19:04:45Z"
      }
    ],
    "model": "iforest",
    "contamination": 0.1
  }'
```

The API will automatically detect and extract all numeric fields from the nested structure, including:
- `kubernetes.node.memory.usage.bytes`
- `kubernetes.node.memory.rss.bytes`
- `kubernetes.node.cpu.usage.nanocores`
- `kubernetes.node.fs.used.bytes`
- `kubernetes.node.fs.available.bytes`
- `kubernetes.node.network.tx.bytes`
- `kubernetes.node.network.rx.bytes`

And skip non-numeric fields like `_id`, `@timestamp`, and string fields.

## Response Format

### Success Response
```json
{
  "status": "success",
  "model_used": "iforest",
  "contamination": 0.1,
  "total_samples": 1000,
  "anomaly_count": 50,
  "anomaly_indices": [10, 25, 45, 150, 230],
  "anomaly_scores": [0.85, 0.92, 0.78, 0.88, 0.95],
  "anomaly_details": [
    {
      "index": 10,
      "document_id": "doc_12345",
      "score": 0.85,
      "values": [85.5, 92.1, 1500.0],
      "timestamp": "2023-10-04T10:30:00Z"
    }
  ],
  "data_shape": [1000, 3],
  "features": ["cpu_usage", "memory_usage", "network_io"],
  "index_queried": "server-metrics",
  "field_mapping": {
    "cpu_usage": "cpu",
    "memory_usage": "memory",
    "network_io": "network"
  }
}
```

### Error Response
```json
{
  "status": "error",
  "error": "Detailed error message"
}
```

## Supported Anomaly Detection Models

1. **Isolation Forest (iforest)**: Effective for high-dimensional datasets
2. **Local Outlier Factor (lof)**: Good for detecting local anomalies
3. **One-Class SVM (ocsvm)**: Suitable for small to medium datasets

## Field Mapping Examples

### Simple Field Mapping
```json
{
  "field_mapping": {
    "cpu_usage": "cpu",
    "memory_usage": "memory"
  }
}
```

### Nested Field Mapping
```json
{
  "field_mapping": {
    "cpu_usage": "system.cpu.usage",
    "memory_usage": "system.memory.usage",
    "disk_read": "system.disk.read_bytes"
  }
}
```

### Complex Nested Paths
```json
{
  "field_mapping": {
    "application_response_time": "metrics.application.response_time",
    "database_query_time": "metrics.database.query_time",
    "cache_hit_rate": "metrics.cache.hit_rate"
  }
}
```

## Configuration

### Elasticsearch Configuration

The service supports various Elasticsearch configurations:

#### Basic Configuration
```json
{
  "es_config": {
    "hosts": ["http://localhost:9200"]
  }
}
```

#### With Authentication
```json
{
  "es_config": {
    "hosts": ["https://es-cluster.example.com:9200"],
    "username": "elastic",
    "password": "your-password"
  }
}
```

#### With SSL/TLS
```json
{
  "es_config": {
    "hosts": ["https://es-cluster.example.com:9200"],
    "ca_certs": "/path/to/ca.crt",
    "verify_certs": true
  }
}
```

## Error Handling

The service provides comprehensive error handling for:

- Invalid JSON format
- Missing required fields
- Elasticsearch connection failures
- Invalid queries
- No data found
- Field extraction errors
- Model parameter validation

## Performance Considerations

1. **Query Optimization**: Use appropriate `size` limits and query filters
2. **Field Selection**: Only include necessary fields in `field_mapping`
3. **Index Optimization**: Ensure proper indexing on timestamp and query fields
4. **Memory Usage**: Large result sets may consume significant memory

## Security

- Use HTTPS for production deployments
- Implement authentication for the API endpoints
- Secure Elasticsearch connections with proper credentials
- Validate and sanitize all inputs

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests for new functionality
5. Submit a pull request

## License

[Add your license information here]

## Support

For issues and questions, please:
1. Check the existing issues
2. Create a new issue with detailed information
3. Include relevant logs and configuration details