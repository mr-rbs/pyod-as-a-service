from flask import Flask, request, jsonify
import numpy as np
from pyod.models.iforest import IForest
from pyod.models.lof import LOF
from pyod.models.ocsvm import OCSVM
from elasticsearch import Elasticsearch
import json
import logging

app = Flask(__name__)

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Available anomaly detection models
MODELS = {
    'iforest': IForest,
    'lof': LOF,
    'ocsvm': OCSVM
}

# Elasticsearch configuration
ES_CONFIG = {
    'hosts': ['http://localhost:9200'],  # Update with your ES host
    'timeout': 30
}

@app.route('/detect', methods=['POST'])
def detect_anomalies():
    """
    Detect anomalies in the provided data.
    
    Expected JSON format:
    {
        "data": [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], ...],
        "model": "iforest",  # optional, defaults to iforest
        "contamination": 0.1  # optional, defaults to 0.1
    }
    """
    try:
        # Parse JSON input
        input_data = request.get_json()
        
        if not input_data:
            return jsonify({
                'error': 'No JSON data provided',
                'status': 'error'
            }), 400
        
        # Validate required 'data' field
        if 'data' not in input_data:
            return jsonify({
                'error': 'Missing required field: data',
                'status': 'error'
            }), 400
        
        # Convert data to numpy array
        data = np.array(input_data['data'])
        
        if data.ndim != 2:
            return jsonify({
                'error': 'Data must be a 2D array (list of lists)',
                'status': 'error'
            }), 400
        
        # Get model type (optional)
        model_type = input_data.get('model', 'iforest').lower()
        
        if model_type not in MODELS:
            return jsonify({
                'error': f'Invalid model type. Available models: {list(MODELS.keys())}',
                'status': 'error'
            }), 400
        
        # Get contamination parameter (optional)
        contamination = input_data.get('contamination', 0.1)
        
        try:
            contamination = float(contamination)
            if not 0 < contamination < 0.5:
                return jsonify({
                    'error': 'Contamination must be between 0 and 0.5',
                    'status': 'error'
                }), 400
        except (ValueError, TypeError):
            return jsonify({
                'error': 'Contamination must be a valid number between 0 and 0.5',
                'status': 'error'
            }), 400
        
        # Initialize and fit the model
        ModelClass = MODELS[model_type]
        
        model = ModelClass(contamination=contamination)
        
        model.fit(data)
        
        # Predict anomalies
        anomaly_labels = model.predict(data)  # 0 for normal, 1 for anomaly
        anomaly_scores = model.decision_function(data)  # Anomaly scores
        
        # Find indices of anomalies
        anomaly_indices = np.where(anomaly_labels == 1)[0].tolist()
        
        # Prepare response
        response = {
            'status': 'success',
            'model_used': model_type,
            'contamination': contamination,
            'total_samples': len(data),
            'anomaly_count': len(anomaly_indices),
            'anomaly_indices': anomaly_indices,
            'anomaly_scores': anomaly_scores.tolist(),
            'data_shape': list(data.shape)
        }
        
        return jsonify(response)
        
    except json.JSONDecodeError:
        return jsonify({
            'error': 'Invalid JSON format',
            'status': 'error'
        }), 400
    
    except Exception as e:
        return jsonify({
            'error': f'An error occurred: {str(e)}',
            'status': 'error'
        }), 500

@app.route('/detect-from-es', methods=['POST'])
def detect_anomalies_from_es():
    """
    Detect anomalies in data fetched from Elasticsearch.
    
    This endpoint supports two modes:
    1. Direct data mode: Pass pre-fetched data from n8n
    2. Query mode: Let the API query Elasticsearch directly
    
    Expected JSON format (Direct data mode - recommended for n8n):
    {
        "data": [
            {"cpu": 45.2, "memory": 78.5, "network": 1024},
            {"cpu": 50.1, "memory": 80.2, "network": 1100},
            ...
        ],
        "field_mapping": {
            "cpu_usage": "cpu",
            "memory_usage": "memory", 
            "network_io": "network"
        },
        "model": "iforest",  # optional, defaults to iforest
        "contamination": 0.1  # optional, defaults to 0.1
    }
    
    Expected JSON format (Query mode):
    {
        "es_config": {
            "hosts": ["http://localhost:9200"],  # optional
            "username": "elastic",                 # optional
            "password": "password"                 # optional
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
    """
    try:
        # Parse JSON input
        input_data = request.get_json()
        
        if not input_data:
            return jsonify({
                'error': 'No JSON data provided',
                'status': 'error'
            }), 400
        
        # Check if we have direct data (from n8n) or need to query ES
        if 'data' in input_data:
            return process_direct_data(input_data)
        elif 'es_query' in input_data:
            return process_es_query(input_data)
        else:
            return jsonify({
                'error': 'Missing required field: either "data" or "es_query" is required',
                'status': 'error'
            }), 400
        
    except json.JSONDecodeError:
        return jsonify({
            'error': 'Invalid JSON format',
            'status': 'error'
        }), 400
    
    except Exception as e:
        logger.error(f"Unexpected error: {str(e)}")
        return jsonify({
            'error': f'An error occurred: {str(e)}',
            'status': 'error'
        }), 500


def process_direct_data(input_data):
    """Process data directly provided (from n8n or other sources).
    
    This function supports two modes:
    1. With field_mapping: Extract specific fields as specified
    2. Without field_mapping: Auto-detect numeric fields from the data
    
    The anomaly detection is performed per-field: for each numeric field,
    it detects which documents have anomalous values for that field.
    """
    data = input_data['data']
    field_mapping = input_data.get('field_mapping', None)
    
    # Convert data to numpy array
    try:
        # Data can be either 2D array or array of objects
        if isinstance(data, list) and len(data) > 0:
            if isinstance(data[0], dict):
                # Array of objects
                if field_mapping:
                    # Extract values using field_mapping
                    data_rows, detected_features = extract_fields_from_objects(data, field_mapping)
                else:
                    # Auto-detect numeric fields
                    data_rows, detected_features = auto_detect_numeric_fields(data)
                
                if len(data_rows) == 0:
                    return jsonify({
                        'error': 'No valid data rows found after field extraction',
                        'status': 'error'
                    }), 404
                
                data = np.array(data_rows)
            elif isinstance(data[0], list):
                # 2D array format
                data = np.array(data)
                if data.ndim != 2:
                    return jsonify({
                        'error': 'Data must be a 2D array (list of lists)',
                        'status': 'error'
                    }), 400
                detected_features = [f'feature_{i}' for i in range(data.shape[1])]
            else:
                return jsonify({
                    'error': 'Data must be an array of objects or array of arrays',
                    'status': 'error'
                }), 400
        else:
            return jsonify({
                'error': 'Data must be a non-empty array',
                'status': 'error'
            }), 400
    except Exception as e:
        return jsonify({
            'error': f'Invalid data format: {str(e)}',
            'status': 'error'
        }), 400
    
    # Get model type and contamination
    model_type = input_data.get('model', 'iforest').lower()
    contamination = input_data.get('contamination', 0.1)
    
    # Validate model type
    if model_type not in MODELS:
        return jsonify({
            'error': f'Invalid model type. Available models: {list(MODELS.keys())}',
            'status': 'error'
        }), 400
    
    # Validate contamination
    try:
        contamination = float(contamination)
        if not 0 < contamination < 0.5:
            return jsonify({
                'error': 'Contamination must be between 0 and 0.5',
                'status': 'error'
            }), 400
    except (ValueError, TypeError):
        return jsonify({
            'error': 'Contamination must be a valid number between 0 and 0.5',
            'status': 'error'
        }), 400
    
    # Initialize and fit the model
    ModelClass = MODELS[model_type]
    model = ModelClass(contamination=contamination)
    model.fit(data)
    
    # Predict anomalies
    anomaly_labels = model.predict(data)
    anomaly_scores = model.decision_function(data)
    
    # Find indices of anomalies
    anomaly_indices = np.where(anomaly_labels == 1)[0].tolist()
    
    # Per-field anomaly detection
    # For each field, detect anomalies across all documents
    per_field_anomalies = {}
    num_samples, num_features = data.shape
    
    for feat_idx in range(num_features):
        field_name = detected_features[feat_idx]
        field_values = data[:, feat_idx].reshape(-1, 1)
        
        # Fit a model for this single field
        field_model = ModelClass(contamination=contamination)
        field_model.fit(field_values)
        
        # Predict anomalies for this field
        field_labels = field_model.predict(field_values)
        field_scores = field_model.decision_function(field_values)
        
        # Find anomalous documents for this field
        field_anomaly_indices = np.where(field_labels == 1)[0].tolist()
        
        if field_anomaly_indices:  # Only include fields with anomalies
            per_field_anomalies[field_name] = {
                'anomaly_indices': field_anomaly_indices,
                'anomaly_count': len(field_anomaly_indices),
                'anomaly_scores': field_scores.tolist(),
                'field_stats': {
                    'mean': float(np.mean(field_values)),
                    'std': float(np.std(field_values)),
                    'min': float(np.min(field_values)),
                    'max': float(np.max(field_values)),
                    'anomaly_threshold': float(np.min(field_scores[field_labels == 1])) if field_anomaly_indices else None
                }
            }
    
    # Prepare response
    response = {
        'status': 'success',
        'model_used': model_type,
        'contamination': contamination,
        'total_samples': num_samples,
        'total_features': num_features,
        'features': detected_features,
        'field_mapping': field_mapping if field_mapping else 'auto-detected',
        # Multi-dimensional anomaly detection results
        'multivariate_anomalies': {
            'anomaly_count': len(anomaly_indices),
            'anomaly_indices': anomaly_indices,
            'anomaly_scores': anomaly_scores.tolist(),
            'description': 'Anomalies detected across all features combined'
        },
        # Per-field anomaly detection results
        'per_field_anomalies': per_field_anomalies,
        'per_field_description': 'For each field, shows which documents have anomalous values for that specific field'
    }
    
    return jsonify(response)


def extract_fields_from_objects(data, field_mapping):
    """Extract specified fields from array of objects."""
    data_rows = []
    for item in data:
        row = []
        valid_row = True
        for field_name, field_path in field_mapping.items():
            # Support nested paths
            value = item
            for path_part in field_path.split('.'):
                if isinstance(value, dict) and path_part in value:
                    value = value[path_part]
                else:
                    value = None
                    break
            
            if value is None:
                valid_row = False
                break
            
            try:
                row.append(float(value))
            except (ValueError, TypeError):
                valid_row = False
                break
        
        if valid_row and len(row) == len(field_mapping):
            data_rows.append(row)
    
    detected_features = list(field_mapping.keys())
    return data_rows, detected_features


def auto_detect_numeric_fields(data):
    """Auto-detect numeric fields from array of objects.
    
    This function analyzes the first few items in the data to identify
    which fields contain numeric values, then extracts those fields from all items.
    Supports deeply nested structures.
    """
    if not data or not isinstance(data[0], dict):
        return [], []
    
    # Sample first few items to detect numeric fields
    sample_size = min(10, len(data))
    numeric_fields = {}
    
    def extract_numeric_fields(obj, prefix='', depth=0, max_depth=5):
        """Recursively extract numeric fields from nested objects."""
        if depth > max_depth or not isinstance(obj, dict):
            return
        
        for key, value in obj.items():
            # Skip common non-numeric fields
            if key.lower() in ['timestamp', '@timestamp', 'time', '@time', 'date', '_id', '_index', '_type', '_score']:
                continue
            
            full_key = f"{prefix}.{key}" if prefix else key
            
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if full_key not in numeric_fields:
                    numeric_fields[full_key] = {'count': 0, 'values': []}
                numeric_fields[full_key]['count'] += 1
                numeric_fields[full_key]['values'].append(value)
            elif isinstance(value, dict):
                # Recursively check nested objects
                extract_numeric_fields(value, full_key, depth + 1, max_depth)
    
    # Extract numeric fields from sampled items
    for item in data[:sample_size]:
        extract_numeric_fields(item)
    
    # Filter fields that appear in most sampled items (at least 50%)
    threshold = sample_size * 0.5
    detected_fields = [field for field, info in numeric_fields.items() 
                      if info['count'] >= threshold]
    
    if not detected_fields:
        return [], []
    
    # Extract values for detected fields from all items
    data_rows = []
    for item in data:
        row = []
        valid_row = True
        for field_path in detected_fields:
            value = item
            for path_part in field_path.split('.'):
                if isinstance(value, dict) and path_part in value:
                    value = value[path_part]
                else:
                    value = None
                    break
            
            if value is None:
                valid_row = False
                break
            
            try:
                row.append(float(value))
            except (ValueError, TypeError):
                valid_row = False
                break
        
        if valid_row and len(row) == len(detected_fields):
            data_rows.append(row)
    
    return data_rows, detected_fields


def process_es_query(input_data):
    """Process Elasticsearch query and detect anomalies."""
    # Validate required fields
    if 'es_query' not in input_data:
        return jsonify({
            'error': 'Missing required field: es_query',
            'status': 'error'
        }), 400
    
    if 'field_mapping' not in input_data:
        return jsonify({
            'error': 'Missing required field: field_mapping',
            'status': 'error'
        }), 400
    
    es_query = input_data['es_query']
    field_mapping = input_data['field_mapping']
    
    # Validate es_query structure
    if 'index' not in es_query:
        return jsonify({
            'error': 'Missing required field in es_query: index',
            'status': 'error'
        }), 400
    
    # Build Elasticsearch query body
    es_body = {}
    if 'query' in es_query:
        es_body['query'] = es_query['query']
    if 'size' in es_query:
        es_body['size'] = es_query['size']
    else:
        es_body['size'] = 10000  # Default max size
    if 'sort' in es_query:
        es_body['sort'] = es_query['sort']
    
    # Connect to Elasticsearch
    es_config = input_data.get('es_config', {})
    hosts = es_config.get('hosts', ES_CONFIG['hosts'])
    timeout = es_config.get('timeout', ES_CONFIG['timeout'])
    
    es_params = {
        'hosts': hosts,
        'timeout': timeout
    }
    
    # Add authentication if provided
    if 'username' in es_config and 'password' in es_config:
        es_params['basic_auth'] = (es_config['username'], es_config['password'])
    
    try:
        es_client = Elasticsearch(**es_params)
        
        # Check if ES is reachable
        if not es_client.ping():
            return jsonify({
                'error': 'Cannot connect to Elasticsearch',
                'status': 'error'
            }), 503
    except Exception as e:
        return jsonify({
            'error': f'Elasticsearch connection failed: {str(e)}',
            'status': 'error'
        }), 503
    
    # Fetch data from Elasticsearch
    try:
        response = es_client.search(
            index=es_query['index'],
            body=es_body
        )
    except Exception as e:
        return jsonify({
            'error': f'Elasticsearch query failed: {str(e)}',
            'status': 'error'
        }), 500
    
    hits = response['hits']['hits']
    
    if len(hits) == 0:
        return jsonify({
            'error': 'No data found matching the query',
            'status': 'error'
        }), 404
    
    # Extract feature values from ES documents
    data_rows = []
    doc_ids = []
    doc_timestamps = []
    
    for hit in hits:
        source = hit['_source']
        row = []
        valid_row = True
        
        for field_name, es_field_path in field_mapping.items():
            # Support nested field paths like "metrics.cpu"
            value = source
            for path_part in es_field_path.split('.'):
                if isinstance(value, dict) and path_part in value:
                    value = value[path_part]
                else:
                    value = None
                    break
            
            if value is None:
                valid_row = False
                break
            
            try:
                row.append(float(value))
            except (ValueError, TypeError):
                valid_row = False
                break
        
        if valid_row and len(row) == len(field_mapping):
            data_rows.append(row)
            doc_ids.append(hit['_id'])
            
            # Extract timestamp if available
            for ts_field in ['timestamp', '@timestamp', 'time', '@time']:
                if ts_field in source:
                    doc_timestamps.append(source[ts_field])
                    break
            else:
                doc_timestamps.append(None)
    
    if len(data_rows) == 0:
        return jsonify({
            'error': 'No valid data rows found after field extraction',
            'status': 'error'
        }), 404
    
    data = np.array(data_rows)
    
    logger.info(f"Extracted {len(data_rows)} valid samples from Elasticsearch")
    
    # Get model type (optional)
    model_type = input_data.get('model', 'iforest').lower()
    
    if model_type not in MODELS:
        return jsonify({
            'error': f'Invalid model type. Available models: {list(MODELS.keys())}',
            'status': 'error'
        }), 400
    
    # Get contamination parameter (optional)
    contamination = input_data.get('contamination', 0.1)
    
    try:
        contamination = float(contamination)
        if not 0 < contamination < 0.5:
            return jsonify({
                'error': 'Contamination must be between 0 and 0.5',
                'status': 'error'
            }), 400
    except (ValueError, TypeError):
        return jsonify({
            'error': 'Contamination must be a valid number between 0 and 0.5',
            'status': 'error'
        }), 400
    
    # Initialize and fit the model
    ModelClass = MODELS[model_type]
    model = ModelClass(contamination=contamination)
    model.fit(data)
    
    # Predict anomalies
    anomaly_labels = model.predict(data)
    anomaly_scores = model.decision_function(data)
    
    # Find indices of anomalies
    anomaly_indices = np.where(anomaly_labels == 1)[0].tolist()
    
    # Build detailed anomaly results with document info
    anomaly_details = []
    for idx in anomaly_indices:
        detail = {
            'index': int(idx),
            'document_id': doc_ids[idx],
            'score': float(anomaly_scores[idx]),
            'values': data_rows[idx]
        }
        if doc_timestamps[idx]:
            detail['timestamp'] = doc_timestamps[idx]
        anomaly_details.append(detail)
    
    # Prepare response
    response = {
        'status': 'success',
        'model_used': model_type,
        'contamination': contamination,
        'total_samples': len(data),
        'anomaly_count': len(anomaly_indices),
        'anomaly_indices': anomaly_indices,
        'anomaly_scores': anomaly_scores.tolist(),
        'anomaly_details': anomaly_details,
        'data_shape': list(data.shape),
        'features': list(field_mapping.keys()),
        'index_queried': es_query['index'],
        'field_mapping': field_mapping
    }
    
    return jsonify(response)

@app.route('/models', methods=['GET'])
def get_available_models():
    """Get list of available anomaly detection models."""
    return jsonify({
        'status': 'success',
        'available_models': list(MODELS.keys()),
        'description': 'Available anomaly detection algorithms in PyOD'
    })

@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint."""
    return jsonify({
        'status': 'healthy',
        'message': 'PyOD Anomaly Detection Service is running'
    })

@app.route('/', methods=['GET'])
def index():
    """Root endpoint with API documentation."""
    return jsonify({
        'status': 'success',
        'message': 'PyOD Anomaly Detection Service',
        'endpoints': {
            '/detect': {
                'method': 'POST',
                'description': 'Detect anomalies in provided data',
                'example': {
                    'data': [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [100.0, 200.0, 300.0]],
                    'model': 'iforest',
                    'contamination': 0.1
                }
            },
            '/detect-from-es': {
                'method': 'POST',
                'description': 'Detect anomalies in data fetched from Elasticsearch',
                'example': {
                    'es_query': {
                        'index': 'server-metrics',
                        'query': {
                            'range': {
                                'timestamp': {
                                    'gte': 'now-1h'
                                }
                            }
                        },
                        'size': 1000
                    },
                    'field_mapping': {
                        'cpu_usage': 'cpu',
                        'memory_usage': 'memory',
                        'network_io': 'network'
                    },
                    'model': 'iforest',
                    'contamination': 0.1
                }
            },
            '/models': {
                'method': 'GET',
                'description': 'Get list of available models'
            },
            '/health': {
                'method': 'GET',
                'description': 'Health check endpoint'
            }
        }
    })

if __name__ == '__main__':
    print("Starting PyOD Anomaly Detection Service...")
    print("Available models:", list(MODELS.keys()))
    app.run(debug=True, host='0.0.0.0', port=5010)