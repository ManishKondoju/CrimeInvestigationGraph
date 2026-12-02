"""Crime field mappings shared by the seeder and the incremental refresh.

Extracted from load_hybrid_data.py so refresh_crimes.py can reuse the exact
same severity, timing and status logic. It cannot simply import the seeder:
that module calls db.clear_all() at import time, so importing it to borrow a
function would wipe the graph.
"""

import random

SEVERITY_MAP = {
    'HOMICIDE': 'critical',
    'CRIMINAL SEXUAL ASSAULT': 'critical',
    'KIDNAPPING': 'critical',
    'ARSON': 'high',
    'ROBBERY': 'high',
    'ASSAULT': 'high',
    'BATTERY': 'high',
    'WEAPONS VIOLATION': 'high',
    'BURGLARY': 'medium',
    'MOTOR VEHICLE THEFT': 'medium',
    'THEFT': 'medium',
    'NARCOTICS': 'medium',
    'CRIMINAL DAMAGE': 'low',
    'DECEPTIVE PRACTICE': 'low',
    'CRIMINAL TRESPASS': 'low',
}

# Realistic time distribution by crime type (start_hour, end_hour)
TIME_DISTRIBUTION = {
    'HOMICIDE': (20, 4),           # 8 PM to 4 AM
    'ROBBERY': (18, 3),            # 6 PM to 3 AM
    'ASSAULT': (19, 2),            # 7 PM to 2 AM
    'BATTERY': (19, 2),            # 7 PM to 2 AM
    'BURGLARY': (1, 5),            # 1 AM to 5 AM (night)
    'THEFT': (10, 18),             # 10 AM to 6 PM (daytime)
    'MOTOR VEHICLE THEFT': (22, 5), # 10 PM to 5 AM
    'NARCOTICS': (14, 23),         # 2 PM to 11 PM
    'CRIMINAL DAMAGE': (0, 6),     # Midnight to 6 AM
    'WEAPONS VIOLATION': (20, 3),  # 8 PM to 3 AM
    'CRIMINAL SEXUAL ASSAULT': (22, 4), # 10 PM to 4 AM
    'KIDNAPPING': (20, 5),         # 8 PM to 5 AM
    'ARSON': (2, 5),               # 2 AM to 5 AM
    'DEFAULT': (8, 22)             # 8 AM to 10 PM (general)
}

def get_realistic_time(crime_type):
    """Generate realistic time based on crime type"""
    time_range = TIME_DISTRIBUTION.get(crime_type, TIME_DISTRIBUTION['DEFAULT'])
    start_hour, end_hour = time_range
    
    if start_hour < end_hour:
        # Normal range (e.g., 10 AM to 6 PM)
        hour = random.randint(start_hour, end_hour)
    else:
        # Wraps around midnight (e.g., 10 PM to 3 AM)
        if random.random() < 0.5:
            hour = random.randint(start_hour, 23)
        else:
            hour = random.randint(0, end_hour)
    
    minute = random.randint(0, 59)
    second = random.randint(0, 59)
    
    return f"{hour:02d}:{minute:02d}:{second:02d}"

def get_severity(crime_type):
    """Map crime type to realistic severity"""
    # Try exact match first
    if crime_type in SEVERITY_MAP:
        return SEVERITY_MAP[crime_type]
    
    # Try partial match
    for key, severity in SEVERITY_MAP.items():
        if key in crime_type.upper():
            return severity
    
    # Default based on common patterns
    if any(word in crime_type.upper() for word in ['MURDER', 'SHOOTING', 'SEXUAL']):
        return 'critical'
    elif any(word in crime_type.upper() for word in ['ASSAULT', 'ROBBERY', 'WEAPON']):
        return 'high'
    elif any(word in crime_type.upper() for word in ['THEFT', 'BURGLARY', 'VEHICLE']):
        return 'medium'
    else:
        return 'low'

def get_status(arrest_made, severity):
    """Generate realistic case status"""
    if arrest_made:
        # Arrested cases more likely to be solved
        return random.choices(
            ['solved', 'under investigation'],
            weights=[0.8, 0.2]
        )[0]
    else:
        # No arrest - distributed across statuses
        if severity == 'critical':
            # Critical cases stay active longer
            return random.choices(
                ['open', 'under investigation', 'cold case'],
                weights=[0.4, 0.5, 0.1]
            )[0]
        else:
            return random.choices(
                ['open', 'under investigation', 'cold case', 'closed'],
                weights=[0.3, 0.3, 0.2, 0.2]
            )[0]

