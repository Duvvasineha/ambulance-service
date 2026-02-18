from flask import Flask, render_template, request, jsonify
from flask_cors import CORS
import firebase_admin
from firebase_admin import credentials, firestore
from datetime import datetime
from math import radians, sin, cos, sqrt, atan2
import os
import json

app = Flask(__name__)
CORS(app)

# Firebase initialization
# try:
#     firebase_config = os.environ.get('FIREBASE_CONFIG')
#     if firebase_config:
#         cred_dict = json.loads(firebase_config)
#         cred = credentials.Certificate(cred_dict)
#     else:
#         cred = credentials.Certificate('firebase-key.json')
    
#     firebase_admin.initialize_app(cred)
#     db = firestore.client()
#     print("✅ Firebase connected!")
# except Exception as e:
#     print(f"❌ Firebase error: {e}")
#     db = None

# Firebase initialization (IMPROVED VERSION)
try:
    cred = None
    
    # Option 1: Check for Secret Files (Render's /etc/secrets/)
    secret_file_path = '/etc/secrets/firebase-key.json'
    if os.path.exists(secret_file_path):
        print(f"✅ Found Firebase credentials at {secret_file_path}")
        cred = credentials.Certificate(secret_file_path)
    
    # Option 2: Check for environment variable
    elif os.environ.get('FIREBASE_CONFIG'):
        print("✅ Found Firebase credentials in environment variable")
        firebase_config = os.environ.get('FIREBASE_CONFIG')
        cred_dict = json.loads(firebase_config)
        cred = credentials.Certificate(cred_dict)
    
    # Option 3: Check local file (for development)
    elif os.path.exists('firebase-key.json'):
        print("✅ Found local Firebase credentials file")
        cred = credentials.Certificate('firebase-key.json')
    
    else:
        raise Exception("❌ No Firebase credentials found! Check Secret Files or Environment Variables in Render.")
    
    # Initialize Firebase
    firebase_admin.initialize_app(cred)
    db = firestore.client()
    print("✅ Firebase Firestore connected successfully!")
    
except Exception as e:
    print(f"❌ Firebase initialization error: {e}")
    print(f"❌ Error type: {type(e).__name__}")
    db = None

def calculate_distance(lat1, lon1, lat2, lon2):
    R = 6371
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
    c = 2 * atan2(sqrt(a), sqrt(1-a))
    return round(R * c, 2)

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/patient')
def patient():
    return render_template('patient.html')

@app.route('/driver')
def driver():
    return render_template('driver.html')

@app.route('/admin')
def admin():
    return render_template('admin.html')

# Emergency Endpoints
@app.route('/api/emergency/create', methods=['POST'])
def create_emergency():
    try:
        if not db:
            return jsonify({'success': False, 'error': 'Database not initialized'}), 500
        
        data = request.json
        emergencies_ref = db.collection('emergencies')
        count = len(list(emergencies_ref.stream()))
        emergency_id = f"EMR{count + 1:04d}"
        
        emergency_data = {
            'id': emergency_id,
            'patient_name': data.get('patient_name', 'Anonymous'),
            'patient_phone': data.get('patient_phone', ''),
            'latitude': float(data['latitude']),
            'longitude': float(data['longitude']),
            'address': data.get('address', ''),
            'emergency_type': data.get('emergency_type', 'accident'),
            'severity': data.get('severity', 'medium'),
            'status': 'waiting',
            'created_at': firestore.SERVER_TIMESTAMP,
            'assigned_ambulance': None,
            'notes': data.get('notes', '')
        }
        
        db.collection('emergencies').document(emergency_id).set(emergency_data)
        
        # Find nearest ambulance
        ambulances = db.collection('ambulances').where('status', '==', 'available').where('is_online', '==', True).stream()
        nearest = None
        min_distance = float('inf')
        
        for ambulance in ambulances:
            amb_data = ambulance.to_dict()
            if amb_data.get('latitude') and amb_data.get('longitude'):
                distance = calculate_distance(
                    emergency_data['latitude'], emergency_data['longitude'],
                    amb_data['latitude'], amb_data['longitude']
                )
                if distance < min_distance:
                    min_distance = distance
                    nearest = {
                        'id': ambulance.id,
                        'driver_name': amb_data['driver_name'],
                        'vehicle_number': amb_data['vehicle_number'],
                        'distance': distance
                    }
        
        response = {'success': True, 'emergency_id': emergency_id}
        if nearest:
            response['nearest_ambulance'] = nearest
        
        return jsonify(response), 201
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400

@app.route('/api/emergencies/active', methods=['GET'])
def get_active_emergencies():
    try:
        if not db:
            return jsonify({'success': False, 'error': 'Database not initialized'}), 500
        
        query = db.collection('emergencies').where('status', 'in', ['waiting', 'assigned', 'en_route'])
        emergencies_list = []
        
        for doc in query.stream():
            data = doc.to_dict()
            data['id'] = doc.id
            if 'created_at' in data and data['created_at']:
                data['created_at'] = data['created_at'].isoformat() if hasattr(data['created_at'], 'isoformat') else str(data['created_at'])
            emergencies_list.append(data)
        
        return jsonify({'success': True, 'emergencies': emergencies_list})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400

# Ambulance Endpoints
@app.route('/api/ambulance/register', methods=['POST'])
def register_ambulance():
    try:
        if not db:
            return jsonify({'success': False, 'error': 'Database not initialized'}), 500
        
        data = request.json
        ambulances_ref = db.collection('ambulances')
        count = len(list(ambulances_ref.stream()))
        ambulance_id = f"AMB{count + 1:04d}"
        
        ambulance_data = {
            'id': ambulance_id,
            'driver_name': data['driver_name'],
            'driver_phone': data['driver_phone'],
            'vehicle_number': data['vehicle_number'],
            'vehicle_type': data.get('vehicle_type', 'Basic'),
            'status': 'available',
            'latitude': 28.6139,
            'longitude': 77.2090,
            'is_online': False,
            'current_emergency': None,
            'rating': 5.0,
            'total_trips': 0,
            'created_at': firestore.SERVER_TIMESTAMP
        }
        
        db.collection('ambulances').document(ambulance_id).set(ambulance_data)
        return jsonify({'success': True, 'ambulance_id': ambulance_id}), 201
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400

@app.route('/api/ambulances/available', methods=['GET'])
def get_available_ambulances():
    try:
        if not db:
            return jsonify({'success': False, 'error': 'Database not initialized'}), 500
        
        ambulances_list = []
        for doc in db.collection('ambulances').stream():
            data = doc.to_dict()
            data['id'] = doc.id
            ambulances_list.append(data)
        
        return jsonify({'success': True, 'ambulances': ambulances_list})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400

@app.route('/api/ambulance/<ambulance_id>/location', methods=['POST'])
def update_location(ambulance_id):
    try:
        if not db:
            return jsonify({'success': False, 'error': 'Database not initialized'}), 500
        
        data = request.json
        db.collection('ambulances').document(ambulance_id).update({
            'latitude': float(data['latitude']),
            'longitude': float(data['longitude']),
            'last_updated': firestore.SERVER_TIMESTAMP
        })
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400

@app.route('/api/ambulance/<ambulance_id>/status', methods=['POST'])
def update_status(ambulance_id):
    try:
        if not db:
            return jsonify({'success': False, 'error': 'Database not initialized'}), 500
        
        data = request.json
        db.collection('ambulances').document(ambulance_id).update({
            'status': data['status'],
            'is_online': data.get('is_online', True),
            'last_updated': firestore.SERVER_TIMESTAMP
        })
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400

@app.route('/api/assign', methods=['POST'])
def assign_ambulance():
    try:
        if not db:
            return jsonify({'success': False, 'error': 'Database not initialized'}), 500
        
        data = request.json
        emergency_id = data['emergency_id']
        ambulance_id = data['ambulance_id']
        
        db.collection('emergencies').document(emergency_id).update({
            'assigned_ambulance': ambulance_id,
            'status': 'assigned',
            'assigned_at': firestore.SERVER_TIMESTAMP
        })
        
        db.collection('ambulances').document(ambulance_id).update({
            'status': 'busy',
            'current_emergency': emergency_id
        })
        
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400

@app.route('/api/emergency/<emergency_id>/complete', methods=['POST'])
def complete_emergency(emergency_id):
    try:
        if not db:
            return jsonify({'success': False, 'error': 'Database not initialized'}), 500
        
        emergency_doc = db.collection('emergencies').document(emergency_id).get()
        if emergency_doc.exists:
            emergency_data = emergency_doc.to_dict()
            ambulance_id = emergency_data.get('assigned_ambulance')
            
            db.collection('emergencies').document(emergency_id).update({
                'status': 'completed',
                'completed_at': firestore.SERVER_TIMESTAMP
            })
            
            if ambulance_id:
                db.collection('ambulances').document(ambulance_id).update({
                    'status': 'available',
                    'current_emergency': None,
                    'total_trips': firestore.Increment(1)
                })
        
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400

@app.route('/health')
def health():
    return jsonify({
        'status': 'healthy',
        'database': 'Firebase Firestore',
        'timestamp': datetime.now().isoformat()
    })

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)