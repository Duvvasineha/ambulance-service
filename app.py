from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from flask_cors import CORS
import firebase_admin
from firebase_admin import credentials, firestore
from datetime import datetime
from math import radians, sin, cos, sqrt, atan2
import os
import json
from functools import wraps

app = Flask(__name__)
app.secret_key = 'your-secret-key-change-in-production'
CORS(app)

# ============================================
# FIREBASE INITIALIZATION
# ============================================

db = None

def init_firebase():
    global db
    try:
        cred = None
        
        # Check Secret Files first
        secret_file_path = '/etc/secrets/firebase-key.json'
        if os.path.exists(secret_file_path):
            print(f"✅ Loading from Secret File: {secret_file_path}")
            cred = credentials.Certificate(secret_file_path)
        elif os.environ.get('FIREBASE_CONFIG'):
            print("✅ Loading from Environment Variable")
            firebase_config = os.environ.get('FIREBASE_CONFIG')
            cred_dict = json.loads(firebase_config)
            cred = credentials.Certificate(cred_dict)
        elif os.path.exists('firebase-key.json'):
            print("✅ Loading from local file")
            cred = credentials.Certificate('firebase-key.json')
        else:
            raise Exception("No Firebase credentials found")
        
        if not firebase_admin._apps:
            firebase_admin.initialize_app(cred)
        
        db = firestore.client()
        print("🎉 Firebase connected successfully!")
        return True
        
    except Exception as e:
        print(f"❌ Firebase error: {e}")
        db = None
        return False

init_firebase()

# ============================================
# HELPER FUNCTIONS
# ============================================

def calculate_distance(lat1, lon1, lat2, lon2):
    R = 6371
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
    c = 2 * atan2(sqrt(a), sqrt(1-a))
    return round(R * c, 2)

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'admin_logged_in' not in session:
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated_function

# ============================================
# AUTHENTICATION ROUTES
# ============================================

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        data = request.json
        email = data.get('email')
        password = data.get('password')
        
        # Hardcoded admin credentials
        if email == 'duvvasi123@gmail.com' and password == 'Neha@12':
            session['admin_logged_in'] = True
            session['admin_email'] = email
            return jsonify({'success': True, 'message': 'Login successful'})
        else:
            return jsonify({'success': False, 'message': 'Invalid credentials'}), 401
    
    return render_template('admin_login.html')

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_logged_in', None)
    session.pop('admin_email', None)
    return redirect(url_for('admin_login'))

# ============================================
# WEB PAGES
# ============================================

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
@admin_required
def admin():
    return render_template('admin.html')

# ============================================
# API ENDPOINTS - EMERGENCIES
# ============================================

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
            'assigned_ambulance_vehicle': None,
            'notes': data.get('notes', '')
        }
        
        db.collection('emergencies').document(emergency_id).set(emergency_data)
        
        # Find and auto-assign nearest ambulance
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
        
        # Auto-assign nearest ambulance
        if nearest:
            db.collection('emergencies').document(emergency_id).update({
                'assigned_ambulance': nearest['id'],
                'assigned_ambulance_vehicle': nearest['vehicle_number'],
                'status': 'assigned',
                'assigned_at': firestore.SERVER_TIMESTAMP
            })
            
            db.collection('ambulances').document(nearest['id']).update({
                'status': 'busy',
                'current_emergency': emergency_id
            })
        
        response = {'success': True, 'emergency_id': emergency_id}
        if nearest:
            response['nearest_ambulance'] = nearest
        
        return jsonify(response), 201
    except Exception as e:
        print(f"Error creating emergency: {e}")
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

@app.route('/api/emergency/<emergency_id>', methods=['GET'])
def get_emergency(emergency_id):
    try:
        if not db:
            return jsonify({'success': False, 'error': 'Database not initialized'}), 500
        
        doc = db.collection('emergencies').document(emergency_id).get()
        
        if doc.exists:
            data = doc.to_dict()
            data['id'] = doc.id
            if 'created_at' in data and data['created_at']:
                data['created_at'] = data['created_at'].isoformat() if hasattr(data['created_at'], 'isoformat') else str(data['created_at'])
            return jsonify({'success': True, 'emergency': data})
        else:
            return jsonify({'success': False, 'error': 'Emergency not found'}), 404
            
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400

# ============================================
# API ENDPOINTS - AMBULANCES
# ============================================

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
            'latitude': 17.385044,  # Hyderabad default
            'longitude': 78.486671,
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
        
        # Get ambulance vehicle number
        amb_doc = db.collection('ambulances').document(ambulance_id).get()
        vehicle_number = amb_doc.to_dict().get('vehicle_number') if amb_doc.exists else None
        
        db.collection('emergencies').document(emergency_id).update({
            'assigned_ambulance': ambulance_id,
            'assigned_ambulance_vehicle': vehicle_number,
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