# Part of Hospital Management. See LICENSE file for full copyright and licensing details.
"""Idempotent Odoo 19 ORM script to seed realistic dummy data for testing.

IMPORTANT:
- Intended to be run exclusively via `odoo-bin shell` targeting the
  `hospital_management` database:

    /home/umair/odoo-19.0/odoo-bin shell \
        -c /home/umair/odoo-19.0/debian/odoo.conf \
        -d hospital_management \
        --no-http \
        < /home/umair/odoo-19.0/custom_addons/hospital_management/scripts/create_hospital_dummy_data.py

- Optional environment variable (no password required):
    HOSPITAL_MANAGER_LOGIN=<login>
  If set, the script uses that exact active non-superuser Hospital Manager
  account. Otherwise, it automatically selects an active internal
  non-superuser user in `hospital_management.group_hospital_manager`
  (preferring one without `base.group_system`).

- Safety guarantees:
  * Aborts immediately unless `env.cr.dbname == 'hospital_management'`.
  * Never uses `sudo()`, raw SQL, or direct PostgreSQL inserts.
  * Never runs ORM writes as `SUPERUSER_ID` or with `su=True`.
  * Leaves `patient_id` and `doctor_id` unset so Odoo sequences generate
    PAT0001... and DOC0001... automatically.
  * Never overwrites, deletes, or modifies existing records.
  * Wraps all writes in a transaction and rolls back completely on error.
"""

from datetime import datetime, time, timedelta
import os

from odoo import SUPERUSER_ID, api, fields
from odoo.exceptions import AccessError, UserError, ValidationError


ALLOWED_DB_NAME = 'hospital_management'
MANAGER_GROUP_XMLID = 'hospital_management.group_hospital_manager'
SYSTEM_GROUP_XMLID = 'base.group_system'
SEED_MARKER = '[HMS-SEED]'
APPT_MARKER_PREFIX = '[HMS-SEED:APPT-'
SEED_EMAIL_DOMAIN = 'hospital-demo.example'
HOSPITAL_MODELS = (
    'hospital.department',
    'hospital.doctor',
    'hospital.patient',
    'hospital.appointment',
)

# ---------------------------------------------------------------------------
# Deterministic dummy data definitions
# ---------------------------------------------------------------------------

DEPARTMENTS_DATA = [
    {
        'key': 'cardiology',
        'name': 'Cardiology',
        'description': (
            'Diagnosis and management of heart and vascular conditions, '
            'including hypertension, arrhythmias, and preventive cardiac care. '
            f'{SEED_MARKER}'
        ),
    },
    {
        'key': 'neurology',
        'name': 'Neurology',
        'description': (
            'Evaluation and treatment of brain, spinal cord, and peripheral '
            'nerve disorders such as migraines, epilepsy, and neuropathy. '
            f'{SEED_MARKER}'
        ),
    },
    {
        'key': 'orthopedics',
        'name': 'Orthopedics',
        'description': (
            'Comprehensive care for musculoskeletal injuries, joint disorders, '
            'spine conditions, sports injuries, and post-fracture rehabilitation. '
            f'{SEED_MARKER}'
        ),
    },
    {
        'key': 'pediatrics',
        'name': 'Pediatrics',
        'description': (
            'Primary and specialized medical care for infants, children, and '
            'adolescents, including immunizations and growth monitoring. '
            f'{SEED_MARKER}'
        ),
    },
    {
        'key': 'dermatology',
        'name': 'Dermatology',
        'description': (
            'Clinical diagnosis and treatment of skin, hair, and nail '
            'conditions, allergy testing, and preventive skin screenings. '
            f'{SEED_MARKER}'
        ),
    },
]

# 20 doctors: exactly 4 per department.
# doctor_id is intentionally omitted so ir.sequence generates DOC0001..DOC0020.
DOCTORS_DATA = [
    # Cardiology (4)
    ('cardiology', 'Dr. Aaron Patel', 'Interventional Cardiology', '+1-555-010-0101', 'seed.doc01.aaron.patel'),
    ('cardiology', 'Dr. Nadia Hassan', 'Cardiac Electrophysiology', '+1-555-010-0102', 'seed.doc02.nadia.hassan'),
    ('cardiology', 'Dr. Robert Kim', 'Preventive Cardiology', '+1-555-010-0103', 'seed.doc03.robert.kim'),
    ('cardiology', 'Dr. Claire Bennett', 'Heart Failure & Echocardiography', '+1-555-010-0104', 'seed.doc04.claire.bennett'),
    # Neurology (4)
    ('neurology', 'Dr. Omar Farooq', 'Stroke & Vascular Neurology', '+1-555-010-0105', 'seed.doc05.omar.farooq'),
    ('neurology', 'Dr. Hannah Brooks', 'Headache & Migraine Medicine', '+1-555-010-0106', 'seed.doc06.hannah.brooks'),
    ('neurology', 'Dr. Viktor Novak', 'Movement Disorders', '+1-555-010-0107', 'seed.doc07.viktor.novak'),
    ('neurology', 'Dr. Priya Sharma', 'Clinical Neurophysiology', '+1-555-010-0108', 'seed.doc08.priya.sharma'),
    # Orthopedics (4)
    ('orthopedics', 'Dr. Daniel Torres', 'Sports Medicine & Arthroscopy', '+1-555-010-0109', 'seed.doc09.daniel.torres'),
    ('orthopedics', 'Dr. Megan Foster', 'Joint Replacement Surgery', '+1-555-010-0110', 'seed.doc10.megan.foster'),
    ('orthopedics', 'Dr. Kenji Sato', 'Spine Surgery', '+1-555-010-0111', 'seed.doc11.kenji.sato'),
    ('orthopedics', 'Dr. Samuel Osei', 'Orthopedic Trauma', '+1-555-010-0112', 'seed.doc12.samuel.osei'),
    # Pediatrics (4)
    ('pediatrics', 'Dr. Sofia Morales', 'General Pediatrics', '+1-555-010-0113', 'seed.doc13.sofia.morales'),
    ('pediatrics', 'Dr. Liam Carter', 'Pediatric Pulmonology', '+1-555-010-0114', 'seed.doc14.liam.carter'),
    ('pediatrics', 'Dr. Aisha Malik', 'Developmental Pediatrics', '+1-555-010-0115', 'seed.doc15.aisha.malik'),
    ('pediatrics', 'Dr. Ethan Wright', 'Pediatric Allergy & Immunology', '+1-555-010-0116', 'seed.doc16.ethan.wright'),
    # Dermatology (4)
    ('dermatology', 'Dr. Olivia Grant', 'Medical Dermatology', '+1-555-010-0117', 'seed.doc17.olivia.grant'),
    ('dermatology', 'Dr. Lucas Meyer', 'Eczema & Contact Dermatitis', '+1-555-010-0118', 'seed.doc18.lucas.meyer'),
    ('dermatology', 'Dr. Mei Lin', 'Dermatosurgery & Skin Screening', '+1-555-010-0119', 'seed.doc19.mei.lin'),
    ('dermatology', 'Dr. David Mensah', 'Clinical Dermatology', '+1-555-010-0120', 'seed.doc20.david.mensah'),
]

# 50 patients (10 per clinical department).
# Tuple format:
#   (dept_key, full_name, age, gender, priority, days_ago_registered, email_prefix, patient_note, appt_note, appt_state)
# patient_id is intentionally omitted so ir.sequence generates PAT0001..PAT0050.
PATIENTS_DATA = [
    # --- Cardiology (10 patients: pat01..pat10) ---
    ('cardiology', 'Arthur Collins', 62, 'male', 'high', 88, 'seed.pat01.arthur.collins',
     'History of hypertension; taking daily ACE inhibitor.',
     'Follow-up ECG and blood pressure medication review.', 'scheduled'),
    ('cardiology', 'Beatrice Alvarez', 58, 'female', 'medium', 84, 'seed.pat02.beatrice.alvarez',
     'Occasional palpitations reported after brisk walking.',
     'Holter monitor evaluation and rhythm consultation.', 'scheduled'),
    ('cardiology', 'Charles Nguyen', 71, 'male', 'high', 81, 'seed.pat03.charles.nguyen',
     'Prior stent placement; requires lipid and BP monitoring.',
     'Post-stent cardiology checkup and cholesterol review.', 'completed'),
    ('cardiology', 'Diana Kowalski', 49, 'female', 'normal', 77, 'seed.pat04.diana.kowalski',
     'Family history of coronary artery disease; routine screening.',
     'Preventive cardiac risk assessment and baseline ECG.', 'scheduled'),
    ('cardiology', 'Edward Boateng', 65, 'male', 'medium', 74, 'seed.pat05.edward.boateng',
     'Mild ankle swelling over the past two weeks.',
     'Echocardiogram review and fluid balance assessment.', 'scheduled'),
    ('cardiology', 'Fatima Zahra', 54, 'female', 'normal', 71, 'seed.pat06.fatima.zahra',
     'Elevated fasting LDL cholesterol on recent lab panel.',
     'Dietary counseling and statin therapy discussion.', 'cancelled'),
    ('cardiology', 'George Papadopoulos', 68, 'male', 'high', 68, 'seed.pat07.george.papadopoulos',
     'Intermittent exertional shortness of breath.',
     'Cardiac stress test briefing and clinical examination.', 'scheduled'),
    ('cardiology', 'Helena Novakova', 46, 'female', 'normal', 65, 'seed.pat08.helena.novakova',
     'Annual executive heart health checkup; no symptoms.',
     'Routine preventive cardiology consultation.', 'scheduled'),
    ('cardiology', 'Ibrahim Siddiqui', 60, 'male', 'medium', 62, 'seed.pat09.ibrahim.siddiqui',
     'Controlled atrial fibrillation; on anticoagulation therapy.',
     'Anticoagulation review and heart rate evaluation.', 'completed'),
    ('cardiology', 'Julia Fernandez', 52, 'female', 'normal', 59, 'seed.pat10.julia.fernandez',
     'Mild dizziness when standing quickly; well hydrated.',
     'Orthostatic blood pressure assessment and consult.', 'scheduled'),

    # --- Neurology (10 patients: pat11..pat20) ---
    ('neurology', 'Kevin Okafor', 34, 'male', 'medium', 57, 'seed.pat11.kevin.okafor',
     'Recurrent throbbing migraines triggered by bright light.',
     'Migraine preventive therapy evaluation.', 'scheduled'),
    ('neurology', 'Laura Takahashi', 41, 'female', 'normal', 55, 'seed.pat12.laura.takahashi',
     'Intermittent tingling in fingertips after prolonged typing.',
     'Nerve conduction study discussion and ergonomics review.', 'scheduled'),
    ('neurology', 'Martin Lindqvist', 67, 'male', 'high', 53, 'seed.pat13.martin.lindqvist',
     'Mild resting hand tremor noted by family over four months.',
     'Movement disorder assessment and neurological exam.', 'completed'),
    ('neurology', 'Nina Petrov', 29, 'female', 'medium', 51, 'seed.pat14.nina.petrov',
     'Tension headaches occurring three times per week.',
     'Headache diary review and treatment plan update.', 'scheduled'),
    ('neurology', 'Owen Gallagher', 56, 'male', 'high', 49, 'seed.pat15.owen.gallagher',
     'Recovering from minor transient ischemic episode.',
     'Vascular neurology follow-up and imaging review.', 'scheduled'),
    ('neurology', 'Paula Mendes', 38, 'female', 'normal', 47, 'seed.pat16.paula.mendes',
     'Occasional vertigo lasting less than one minute.',
     'Balance testing and vestibular neurology checkup.', 'cancelled'),
    ('neurology', 'Quentin Dubois', 45, 'male', 'medium', 45, 'seed.pat17.quentin.dubois',
     'Chronic insomnia with morning fatigue and poor focus.',
     'Sleep neurology screening and lifestyle review.', 'scheduled'),
    ('neurology', 'Rachel Goldstein', 63, 'female', 'medium', 43, 'seed.pat18.rachel.goldstein',
     'Progressive numbness in toes; diabetic history.',
     'Peripheral neuropathy evaluation and foot exam.', 'scheduled'),
    ('neurology', 'Saeed Al-Mansoor', 50, 'male', 'normal', 41, 'seed.pat19.saeed.almansoor',
     'Follow-up after mild concussion from cycling fall.',
     'Post-concussion recovery and cognitive clearance.', 'completed'),
    ('neurology', 'Tara Reynolds', 31, 'other', 'normal', 39, 'seed.pat20.tara.reynolds',
     'Visual aura episodes without severe headache.',
     'Neurological evaluation for ocular migraine aura.', 'scheduled'),

    # --- Orthopedics (10 patients: pat21..pat30) ---
    ('orthopedics', 'Umar Farhat', 28, 'male', 'medium', 37, 'seed.pat21.umar.farhat',
     'Twisted right knee during weekend football match.',
     'Ligament stability exam and knee MRI review.', 'scheduled'),
    ('orthopedics', 'Valerie Chen', 64, 'female', 'high', 35, 'seed.pat22.valerie.chen',
     'Bilateral knee osteoarthritis limiting stair climbing.',
     'Joint care plan and orthopedic surgical consult.', 'scheduled'),
    ('orthopedics', 'Walter Hoffman', 47, 'male', 'normal', 33, 'seed.pat23.walter.hoffman',
     'Lower back stiffness radiating briefly into left hip.',
     'Lumbar spine evaluation and physiotherapy referral.', 'completed'),
    ('orthopedics', 'Ximena Rojas', 36, 'female', 'medium', 31, 'seed.pat24.ximena.rojas',
     'Healed distal radius fracture following cast removal.',
     'Post-fracture wrist mobility check and X-ray review.', 'scheduled'),
    ('orthopedics', 'Yusuf Demir', 53, 'male', 'normal', 29, 'seed.pat25.yusuf.demir',
     'Right shoulder discomfort when lifting overhead.',
     'Rotator cuff assessment and ultrasound review.', 'cancelled'),
    ('orthopedics', 'Zara Mahmood', 24, 'female', 'normal', 27, 'seed.pat26.zara.mahmood',
     'Plantar heel pain worse on first morning steps.',
     'Gait analysis and plantar fasciitis management.', 'scheduled'),
    ('orthopedics', 'Adam Kowalczyk', 42, 'male', 'medium', 25, 'seed.pat27.adam.kowalczyk',
     'Chronic lateral elbow pain from tennis and desk work.',
     'Elbow tendonitis evaluation and bracing advice.', 'scheduled'),
    ('orthopedics', 'Brenda Okonkwo', 70, 'female', 'high', 23, 'seed.pat28.brenda.okonkwo',
     'Six-week follow-up after right hip replacement.',
     'Post-arthroplasty alignment check and rehab update.', 'scheduled'),
    ('orthopedics', 'Carlos Herrera', 39, 'male', 'normal', 21, 'seed.pat29.carlos.herrera',
     'Recurring ankle sprains on uneven trails.',
     'Ankle instability assessment and strengthening plan.', 'cancelled'),
    ('orthopedics', 'Denise Park', 33, 'other', 'normal', 19, 'seed.pat30.denise.park',
     'Neck muscle tightness from prolonged laptop posture.',
     'Cervical posture assessment and mobility consult.', 'scheduled'),

    # --- Pediatrics (10 patients: pat31..pat40) ---
    ('pediatrics', 'Leo Martinez', 7, 'male', 'normal', 18, 'seed.pat31.leo.martinez',
     'Routine school-age growth check and booster schedule.',
     'Annual pediatric wellness exam and vaccination review.', 'scheduled'),
    ('pediatrics', 'Maya Iqbal', 5, 'female', 'medium', 17, 'seed.pat32.maya.iqbal',
     'Mild nighttime wheezing during pollen season.',
     'Pediatric asthma action plan and lung exam.', 'scheduled'),
    ('pediatrics', 'Noah Jenkins', 11, 'male', 'normal', 16, 'seed.pat33.noah.jenkins',
     'Sports physical required for youth swim team.',
     'Pre-participation pediatric sports clearance exam.', 'completed'),
    ('pediatrics', 'Chloe Tan', 3, 'female', 'medium', 15, 'seed.pat34.chloe.tan',
     'Mild speech delay noted at preschool check-in.',
     'Developmental milestone evaluation and parent consult.', 'scheduled'),
    ('pediatrics', 'Isaac Mensah', 9, 'male', 'high', 14, 'seed.pat35.isaac.mensah',
     'History of peanut sensitivity; carries auto-injector.',
     'Pediatric allergy follow-up and emergency plan review.', 'scheduled'),
    ('pediatrics', 'Amara Osei', 6, 'female', 'normal', 13, 'seed.pat36.amara.osei',
     'Recovering from ear infection; fever resolved.',
     'Follow-up otoscopic ear check and recovery review.', 'cancelled'),
    ('pediatrics', 'Felix Weber', 13, 'male', 'normal', 12, 'seed.pat37.felix.weber',
     'Adolescent wellness visit and scoliosis screening.',
     'Annual teen checkup and nutritional counseling.', 'scheduled'),
    ('pediatrics', 'Layla Abbasi', 4, 'female', 'normal', 11, 'seed.pat38.layla.abbasi',
     'Routine early childhood vision and hearing screen.',
     'Preschool developmental and immunization visit.', 'scheduled'),
    ('pediatrics', 'Gabriel Costa', 8, 'male', 'medium', 10, 'seed.pat39.gabriel.costa',
     'Intermittent seasonal rhinitis affecting sleep quality.',
     'Pediatric allergy symptom review and care plan.', 'completed'),
    ('pediatrics', 'Hannah Al-Rashid', 15, 'female', 'normal', 9, 'seed.pat40.hannah.alrashid',
     'Teen athlete fatigue check; iron panel requested.',
     'Adolescent nutrition and lab results review.', 'scheduled'),

    # --- Dermatology (10 patients: pat41..pat50) ---
    ('dermatology', 'Ian Fletcher', 44, 'male', 'normal', 8, 'seed.pat41.ian.fletcher',
     'Annual full-body skin check due to outdoor occupation.',
     'Routine dermatoscopic mole and skin cancer screening.', 'scheduled'),
    ('dermatology', 'Jasmine Kaur', 26, 'female', 'medium', 8, 'seed.pat42.jasmine.kaur',
     'Persistent facial acne unresponsive to OTC cleansers.',
     'Medical dermatology acne regimen consultation.', 'scheduled'),
    ('dermatology', 'Kenneth Zhao', 59, 'male', 'medium', 7, 'seed.pat43.kenneth.zhao',
     'Dry scaly patches on elbows and knees.',
     'Psoriasis management check and topical therapy review.', 'completed'),
    ('dermatology', 'Lina Svensson', 32, 'female', 'normal', 7, 'seed.pat44.lina.svensson',
     'Seasonal flare of mild eczema on hands.',
     'Eczema barrier repair plan and trigger discussion.', 'scheduled'),
    ('dermatology', 'Mohammed Raza', 37, 'male', 'normal', 6, 'seed.pat45.mohammed.raza',
     'Gradual scalp irritation and flaking for two months.',
     'Seborrheic dermatitis evaluation and care guidance.', 'cancelled'),
    ('dermatology', 'Natalie Brooks', 51, 'female', 'high', 6, 'seed.pat46.natalie.brooks',
     'Changing pigmented mole on upper back noticed recently.',
     'Priority dermatoscopy evaluation and biopsy consult.', 'scheduled'),
    ('dermatology', 'Oscar Lindholm', 22, 'male', 'normal', 5, 'seed.pat47.oscar.lindholm',
     'Redness on forearms after new laundry detergent.',
     'Contact dermatitis assessment and patch-test plan.', 'scheduled'),
    ('dermatology', 'Priyanka Nair', 35, 'female', 'medium', 4, 'seed.pat48.priyanka.nair',
     'Facial flushing worsened by heat and spicy food.',
     'Rosacea management consultation and skincare plan.', 'scheduled'),
    ('dermatology', 'Rafael Silva', 48, 'other', 'normal', 3, 'seed.pat49.rafael.silva',
     'Brittle nails with mild ridging over six months.',
     'Clinical nail examination and diagnostic review.', 'cancelled'),
    ('dermatology', 'Sophia Rossi', 30, 'female', 'normal', 2, 'seed.pat50.sophia.rossi',
     'Follow-up after minor cryotherapy for benign lesion.',
     'Post-procedure skin healing check and follow-up.', 'scheduled'),
]


# ---------------------------------------------------------------------------
# Validation and helper functions
# ---------------------------------------------------------------------------

def _assert_target_database(env):
    """Abort immediately if not connected to the exact allowed database."""
    db_name = env.cr.dbname
    if db_name != ALLOWED_DB_NAME:
        raise RuntimeError(
            f'SAFETY ABORT: Connected database is {db_name!r}, not '
            f'{ALLOWED_DB_NAME!r}. No records were read or modified.'
        )
    print(f'[OK] Verified target database: {db_name}')


def _select_manager_env(bootstrap_env):
    """Return a non-superuser ORM environment for an authorized Hospital Manager.

    Never uses sudo() and explicitly verifies su=False, uid != SUPERUSER_ID,
    non-portal status, Hospital Manager group membership, and model ACLs.
    """
    manager_group = bootstrap_env.ref(MANAGER_GROUP_XMLID, raise_if_not_found=False)
    if not manager_group:
        raise RuntimeError(
            f'Security group {MANAGER_GROUP_XMLID!r} was not found. '
            'Is the hospital_management module installed on this database?'
        )

    requested_login = (os.environ.get('HOSPITAL_MANAGER_LOGIN') or '').strip()
    user_model = bootstrap_env['res.users']

    if requested_login:
        selected_user = user_model.search(
            [('login', '=', requested_login), ('active', '=', True)],
            limit=1,
        )
        if not selected_user:
            raise RuntimeError(
                f'Requested HOSPITAL_MANAGER_LOGIN={requested_login!r} '
                'was not found or is inactive.'
            )
    else:
        # Odoo 19 uses res.groups.all_user_ids (includes direct and implied members).
        candidates = manager_group.all_user_ids.filtered(
            lambda u: u.active and not u.share and u.id != SUPERUSER_ID
        )
        if not candidates:
            raise RuntimeError(
                'No active internal non-superuser account belongs to '
                f'{MANAGER_GROUP_XMLID!r}. Create or assign a Hospital Manager '
                'user in Odoo (Settings -> Users & Companies -> Users) and '
                'optionally pass its login via HOSPITAL_MANAGER_LOGIN.'
            )

        non_system_candidates = candidates.filtered(
            lambda u: not u.has_group(SYSTEM_GROUP_XMLID)
        )
        if non_system_candidates:
            selected_user = non_system_candidates.sorted('id')[0]
        else:
            selected_user = candidates.sorted('id')[0]
            print(
                '[INFO] No non-system Hospital Manager user found; using '
                f'internal non-superuser account {selected_user.login!r} '
                f'(id={selected_user.id}) with su=False. For strictest '
                'isolation, consider creating a dedicated Hospital Manager '
                'without Settings/Admin rights.'
            )

    if selected_user.id == SUPERUSER_ID:
        raise RuntimeError('SAFETY ABORT: Selected user is SUPERUSER_ID.')
    if selected_user.share:
        raise RuntimeError(
            f'SAFETY ABORT: User {selected_user.login!r} is a portal/public user.'
        )
    if not selected_user.has_group(MANAGER_GROUP_XMLID):
        raise RuntimeError(
            f'SAFETY ABORT: User {selected_user.login!r} does not belong to '
            f'{MANAGER_GROUP_XMLID!r}.'
        )

    # Build an explicit non-superuser environment (su=False) using the user's context.
    user_ctx = {'lang': selected_user.lang or 'en_US', 'tz': selected_user.tz or 'UTC'}
    manager_env = api.Environment(bootstrap_env.cr, selected_user.id, user_ctx, su=False)

    if manager_env.su:
        raise RuntimeError('SAFETY ABORT: Manager environment unexpectedly has su=True.')
    if manager_env.uid == SUPERUSER_ID:
        raise RuntimeError('SAFETY ABORT: Manager environment uid is SUPERUSER_ID.')

    # Verify ACL access for all target models (Odoo 19 unified check_access API).
    for model_name in HOSPITAL_MODELS:
        model = manager_env[model_name]
        for operation in ('read', 'create', 'write'):
            model.check_access(operation)

    print(
        f'[OK] Running ORM writes as non-superuser {manager_env.user.login!r} '
        f'(uid={manager_env.uid}, su={manager_env.su}, group=Hospital Manager)'
    )
    return manager_env


def _generate_future_weekdays_slots(start_utc, count):
    """Generate `count` unique future weekday appointment timestamps (UTC).

    Slots run from 09:00 to 16:30 in 30-minute increments (16 slots/day).
    Every slot across the entire returned list is strictly unique and in the future.
    """
    slots = []
    current_date = (start_utc + timedelta(days=1)).date()
    slot_times = [
        time(hour, minute)
        for hour in range(9, 17)
        for minute in (0, 30)
    ]

    while len(slots) < count:
        if current_date.weekday() < 5:  # Monday (0) .. Friday (4)
            for slot_time in slot_times:
                dt = datetime.combine(current_date, slot_time)
                if dt > start_utc:
                    slots.append(dt)
                    if len(slots) == count:
                        break
        current_date += timedelta(days=1)

    return slots


def _generate_past_weekdays_slots(end_utc, count):
    """Generate `count` unique past weekday appointment timestamps (UTC).

    Slots run from 16:30 down to 09:00 in 30-minute increments on prior weekdays.
    Every slot across the entire returned list is strictly unique and in the past.
    """
    slots = []
    current_date = (end_utc - timedelta(days=1)).date()
    slot_times = [
        time(hour, minute)
        for hour in range(16, 8, -1)
        for minute in (30, 0)
    ]

    while len(slots) < count:
        if current_date.weekday() < 5:  # Monday (0) .. Friday (4)
            for slot_time in slot_times:
                dt = datetime.combine(current_date, slot_time)
                if dt < end_utc:
                    slots.append(dt)
                    if len(slots) == count:
                        break
        current_date -= timedelta(days=1)

    return slots


def _next_available_slot(
    appointment_model,
    doctor_id,
    candidate_dt,
    used_slots_by_doctor,
    step_minutes=30,
):
    """Find the first free weekday slot for a doctor without timestamp collision.

    Uses positive `step_minutes` to keep future appointments in the future and
    negative `step_minutes` to keep completed appointments strictly in the past.
    """
    dt = candidate_dt
    doctor_used = used_slots_by_doctor.setdefault(doctor_id, set())

    for _ in range(500):
        # Keep slots on weekdays between 09:00 and 16:30.
        if step_minutes >= 0:
            if dt.weekday() >= 5 or dt.hour >= 17:
                dt = datetime.combine(dt.date() + timedelta(days=1), time(9, 0))
                continue
        else:
            if dt.weekday() >= 5 or dt.hour < 9:
                dt = datetime.combine(dt.date() - timedelta(days=1), time(16, 30))
                continue

        if dt not in doctor_used:
            conflict_count = appointment_model.search_count([
                ('doctor_id', '=', doctor_id),
                ('appointment_date', '=', fields.Datetime.to_string(dt)),
            ])
            if conflict_count == 0:
                doctor_used.add(dt)
                return dt

        dt += timedelta(minutes=step_minutes)

    raise RuntimeError(f'Could not find a collision-free slot for doctor_id={doctor_id}.')


def _validate_seed_definitions():
    """Sanity-check static seed definitions before touching the database."""
    if len(DEPARTMENTS_DATA) != 5:
        raise RuntimeError(f'Expected 5 departments, got {len(DEPARTMENTS_DATA)}.')
    if len(DOCTORS_DATA) != 20:
        raise RuntimeError(f'Expected 20 doctors, got {len(DOCTORS_DATA)}.')
    if len(PATIENTS_DATA) != 50:
        raise RuntimeError(f'Expected 50 patients, got {len(PATIENTS_DATA)}.')

    doc_names = [d[1] for d in DOCTORS_DATA]
    doc_phones = [d[3] for d in DOCTORS_DATA]
    doc_emails = [f'{d[4]}@{SEED_EMAIL_DOMAIN}' for d in DOCTORS_DATA]
    if len(set(doc_names)) != 20 or len(set(doc_phones)) != 20 or len(set(doc_emails)) != 20:
        raise RuntimeError('Doctor seed definitions contain duplicate name, phone, or email.')

    pat_names = [p[1] for p in PATIENTS_DATA]
    pat_emails = [f'{p[6]}@{SEED_EMAIL_DOMAIN}' for p in PATIENTS_DATA]
    if len(set(pat_names)) != 50 or len(set(pat_emails)) != 50:
        raise RuntimeError('Patient seed definitions contain duplicate name or email.')

    # Ensure exactly 4 doctors per department.
    dept_keys = {d['key'] for d in DEPARTMENTS_DATA}
    for key in dept_keys:
        doc_count = sum(1 for d in DOCTORS_DATA if d[0] == key)
        if doc_count != 4:
            raise RuntimeError(f'Department {key!r} has {doc_count} doctors (expected 4).')


def _new_stats():
    return {
        'created': 0,
        'already_existing': 0,
        'reused_manual': 0,
        'skipped': 0,
        'errors': [],
    }


def _print_summary(stats, verification, pre_counts):
    """Print structured execution and verification summary."""
    print('\n' + '=' * 74)
    print('HOSPITAL MANAGEMENT DUMMY DATA SUMMARY')
    print('=' * 74)
    print(
        f"{'Model':<14} {'Expected':>8} {'Pre-Manual':>10} {'Pre-Seed':>9} "
        f"{'Created':>8} {'Skipped':>8} {'Post-Seed':>9} {'Post-All':>9}"
    )
    print('-' * 74)

    expected_map = {
        'Departments': 5,
        'Doctors': 20,
        'Patients': 50,
        'Appointments': 50,
    }
    total_expected = 0
    total_pre_manual = 0
    total_pre_seed = 0
    total_created = 0
    total_skipped = 0
    total_post_seed = 0
    total_post_all = 0
    all_errors = []

    for label, expected in expected_map.items():
        s = stats[label]
        v = verification[label]
        p = pre_counts[label]
        total_expected += expected
        total_pre_manual += p['manual']
        total_pre_seed += p['seed']
        total_created += s['created']
        total_skipped += s['skipped']
        total_post_seed += v['seed']
        total_post_all += v['all']
        all_errors.extend(f'{label}: {err}' for err in s['errors'])

        print(
            f"{label:<14} {expected:>8} {p['manual']:>10} {p['seed']:>9} "
            f"{s['created']:>8} {s['skipped']:>8} {v['seed']:>9} {v['all']:>9}"
        )

    print('-' * 74)
    print(
        f"{'Total':<14} {total_expected:>8} {total_pre_manual:>10} {total_pre_seed:>9} "
        f"{total_created:>8} {total_skipped:>8} {total_post_seed:>9} {total_post_all:>9}"
    )
    print('=' * 74)

    # Extra appointment state breakdown & doctor coverage check
    print('\nAppointment State Breakdown (generated seed records):')
    for state_key, state_count in verification['appt_states'].items():
        print(f'  - {state_key}: {state_count}')
    print(
        f"Doctors with >= 1 generated appointment: "
        f"{verification['doctors_with_appts']} / {verification['Doctors']['seed']}"
    )
    print(
        f"Sample generated Patient IDs: {', '.join(verification['sample_patient_ids']) or 'none'}"
    )
    print(
        f"Sample generated Doctor IDs:  {', '.join(verification['sample_doctor_ids']) or 'none'}"
    )

    if stats['Departments']['reused_manual']:
        print(
            f"\n[INFO] Reused {stats['Departments']['reused_manual']} active "
            'manually-created department(s) without modifying them.'
        )

    if all_errors:
        print('\nErrors:')
        for err in all_errors:
            print(f'  - {err}')
    else:
        print('\nErrors: None')


# ---------------------------------------------------------------------------
# Main execution
# ---------------------------------------------------------------------------

def seed_hospital_data(bootstrap_env):
    """Validate environment, seed dummy records transactionally, and verify."""
    _validate_seed_definitions()
    _assert_target_database(bootstrap_env)
    env = _select_manager_env(bootstrap_env)

    dept_model = env['hospital.department']
    doc_model = env['hospital.doctor']
    pat_model = env['hospital.patient']
    appt_model = env['hospital.appointment']

    seed_doc_emails = [f'{d[4]}@{SEED_EMAIL_DOMAIN}' for d in DOCTORS_DATA]
    seed_pat_emails = [f'{p[6]}@{SEED_EMAIL_DOMAIN}' for p in PATIENTS_DATA]
    seed_dept_names = [d['name'] for d in DEPARTMENTS_DATA]

    # Snapshot pre-execution counts (distinguish generated vs. pre-existing manual records).
    pre_dept_seed = dept_model.search_count([
        ('name', 'in', seed_dept_names),
        ('description', 'ilike', SEED_MARKER),
    ])
    pre_dept_all = dept_model.search_count([])

    pre_doc_seed = doc_model.search_count([('email', 'in', seed_doc_emails)])
    pre_doc_all = doc_model.search_count([])

    pre_pat_seed = pat_model.search_count([('email', 'in', seed_pat_emails)])
    pre_pat_all = pat_model.search_count([])

    pre_appt_seed = appt_model.search_count([('notes', 'ilike', APPT_MARKER_PREFIX)])
    pre_appt_all = appt_model.search_count([])

    pre_counts = {
        'Departments': {'seed': pre_dept_seed, 'manual': max(0, pre_dept_all - pre_dept_seed)},
        'Doctors': {'seed': pre_doc_seed, 'manual': max(0, pre_doc_all - pre_doc_seed)},
        'Patients': {'seed': pre_pat_seed, 'manual': max(0, pre_pat_all - pre_pat_seed)},
        'Appointments': {'seed': pre_appt_seed, 'manual': max(0, pre_appt_all - pre_appt_seed)},
    }

    stats = {
        'Departments': _new_stats(),
        'Doctors': _new_stats(),
        'Patients': _new_stats(),
        'Appointments': _new_stats(),
    }

    try:
        with env.cr.savepoint():
            # ---------------------------------------------------------------
            # A. Departments (5)
            # ---------------------------------------------------------------
            dept_by_key = {}
            for dept_data in DEPARTMENTS_DATA:
                existing = dept_model.with_context(active_test=False).search(
                    [('name', '=', dept_data['name'])],
                    limit=1,
                )
                if existing:
                    if not existing.active:
                        raise RuntimeError(
                            f"Department {dept_data['name']!r} already exists but is "
                            'archived (active=False). Aborting without modifying it.'
                        )
                    if SEED_MARKER in (existing.description or ''):
                        stats['Departments']['already_existing'] += 1
                        stats['Departments']['skipped'] += 1
                    else:
                        # Existing manually created active department: reuse without modifying.
                        stats['Departments']['reused_manual'] += 1
                        stats['Departments']['skipped'] += 1
                        print(
                            f"[INFO] Reusing existing manual department "
                            f"{existing.name!r} (id={existing.id}) without modification."
                        )
                    dept_by_key[dept_data['key']] = existing
                    continue

                created_dept = dept_model.create({
                    'name': dept_data['name'],
                    'description': dept_data['description'],
                    'active': True,
                })
                dept_by_key[dept_data['key']] = created_dept
                stats['Departments']['created'] += 1

            # ---------------------------------------------------------------
            # B. Doctors (20 — 4 per department)
            # ---------------------------------------------------------------
            doctors_by_dept = {d['key']: [] for d in DEPARTMENTS_DATA}
            for dept_key, name, specialization, phone, email_prefix in DOCTORS_DATA:
                email = f'{email_prefix}@{SEED_EMAIL_DOMAIN}'
                existing_doc = doc_model.search([('email', '=', email)], limit=1)
                if existing_doc:
                    stats['Doctors']['already_existing'] += 1
                    stats['Doctors']['skipped'] += 1
                    doctors_by_dept[dept_key].append(existing_doc)
                    if existing_doc.department_id.id != dept_by_key[dept_key].id:
                        print(
                            f"[WARN] Existing seeded doctor {email!r} is in department "
                            f"{existing_doc.department_id.name!r}; left unmodified."
                        )
                    continue

                # Omit doctor_id so ir.sequence ('hospital.doctor') assigns DOC0001...
                created_doc = doc_model.create({
                    'name': name,
                    'specialization': specialization,
                    'phone': phone,
                    'email': email,
                    'department_id': dept_by_key[dept_key].id,
                })
                doctors_by_dept[dept_key].append(created_doc)
                stats['Doctors']['created'] += 1

            # ---------------------------------------------------------------
            # C. Patients (50)
            # ---------------------------------------------------------------
            today = fields.Date.context_today(env.user)
            patients_with_meta = []
            for idx, pat_tuple in enumerate(PATIENTS_DATA, start=1):
                (
                    dept_key, full_name, age, gender, priority,
                    days_ago, email_prefix, patient_note, appt_note, appt_state,
                ) = pat_tuple
                email = f'{email_prefix}@{SEED_EMAIL_DOMAIN}'
                phone = f'+1-555-011-{idx:04d}'
                existing_pat = pat_model.search([('email', '=', email)], limit=1)
                if existing_pat:
                    stats['Patients']['already_existing'] += 1
                    stats['Patients']['skipped'] += 1
                    patients_with_meta.append(
                        (idx, dept_key, existing_pat, appt_note, appt_state)
                    )
                    continue

                reg_date = fields.Date.to_string(today - timedelta(days=days_ago))
                # Omit patient_id so ir.sequence ('hospital.patient') assigns PAT0001...
                created_pat = pat_model.create({
                    'name': full_name,
                    'age': age,
                    'gender': gender,
                    'phone': phone,
                    'email': email,
                    'registration_date': reg_date,
                    'priority': priority,
                    'notes': f'{patient_note} {SEED_MARKER}',
                })
                stats['Patients']['created'] += 1
                patients_with_meta.append(
                    (idx, dept_key, created_pat, appt_note, appt_state)
                )

            # ---------------------------------------------------------------
            # D. Appointments (50 — 1 per patient, spread across all 20 doctors)
            #    - 35 scheduled: future weekday slots
            #    -  8 completed: past weekday slots (created scheduled, then completed)
            #    -  7 cancelled: future weekday slots (created scheduled, then cancelled)
            # ---------------------------------------------------------------
            now_utc = fields.Datetime.now().replace(microsecond=0)
            completed_count = sum(1 for item in patients_with_meta if item[4] == 'completed')
            future_count = len(patients_with_meta) - completed_count

            past_slots = _generate_past_weekdays_slots(now_utc, completed_count)
            future_slots = _generate_future_weekdays_slots(now_utc, future_count)
            past_slot_idx = 0
            future_slot_idx = 0

            used_slots_by_doctor = {}
            dept_round_robin = {d['key']: 0 for d in DEPARTMENTS_DATA}

            for idx, dept_key, patient, appt_note, target_state in patients_with_meta:
                marker = f'{APPT_MARKER_PREFIX}{idx:02d}]'
                existing_appt = appt_model.search([('notes', 'ilike', marker)], limit=1)
                if existing_appt:
                    stats['Appointments']['already_existing'] += 1
                    stats['Appointments']['skipped'] += 1
                    if existing_appt.doctor_id and existing_appt.appointment_date:
                        used_slots_by_doctor.setdefault(existing_appt.doctor_id.id, set()).add(
                            existing_appt.appointment_date
                        )
                    if target_state == 'completed':
                        past_slot_idx += 1
                    else:
                        future_slot_idx += 1
                    dept_round_robin[dept_key] += 1
                    continue

                dept_doctors = doctors_by_dept[dept_key]
                doctor = dept_doctors[dept_round_robin[dept_key] % len(dept_doctors)]
                dept_round_robin[dept_key] += 1

                if target_state == 'completed':
                    candidate_dt = past_slots[past_slot_idx]
                    past_slot_idx += 1
                    step_minutes = -30
                else:
                    candidate_dt = future_slots[future_slot_idx]
                    future_slot_idx += 1
                    step_minutes = 30

                appt_dt = _next_available_slot(
                    appt_model,
                    doctor.id,
                    candidate_dt,
                    used_slots_by_doctor,
                    step_minutes=step_minutes,
                )

                if target_state == 'completed' and appt_dt >= now_utc:
                    raise RuntimeError(
                        f'SAFETY ABORT: Completed appointment {marker} resolved to '
                        f'non-past timestamp {appt_dt}.'
                    )
                if target_state == 'scheduled' and appt_dt <= now_utc:
                    raise RuntimeError(
                        f'SAFETY ABORT: Scheduled appointment {marker} resolved to '
                        f'non-future timestamp {appt_dt}.'
                    )

                # Always create in default 'scheduled' state first, then use workflow actions.
                created_appt = appt_model.create({
                    'patient_id': patient.id,
                    'doctor_id': doctor.id,
                    'appointment_date': fields.Datetime.to_string(appt_dt),
                    'notes': f'{appt_note} {marker}',
                })
                if target_state == 'completed':
                    created_appt.action_complete()
                elif target_state == 'cancelled':
                    created_appt.action_cancel()
                elif target_state != 'scheduled':
                    raise RuntimeError(f'Invalid target appointment state: {target_state!r}')

                stats['Appointments']['created'] += 1

            # ---------------------------------------------------------------
            # Verification inside transaction (via ORM, non-superuser)
            # ---------------------------------------------------------------
            seed_docs = doc_model.search([('email', 'in', seed_doc_emails)], order='doctor_id asc')
            seed_pats = pat_model.search([('email', 'in', seed_pat_emails)], order='patient_id asc')
            seed_appts = appt_model.search([('notes', 'ilike', APPT_MARKER_PREFIX)])
            seed_depts_marked = dept_model.search([
                ('name', 'in', seed_dept_names),
                ('description', 'ilike', SEED_MARKER),
            ])

            state_counts = {
                'scheduled': 0,
                'completed': 0,
                'cancelled': 0,
            }
            doctors_seen = set()
            for appt in seed_appts:
                if appt.state in state_counts:
                    state_counts[appt.state] += 1
                if appt.doctor_id:
                    doctors_seen.add(appt.doctor_id.id)

            verification = {
                'Departments': {
                    'seed': len(seed_depts_marked),
                    'all': dept_model.search_count([]),
                },
                'Doctors': {
                    'seed': len(seed_docs),
                    'all': doc_model.search_count([]),
                },
                'Patients': {
                    'seed': len(seed_pats),
                    'all': pat_model.search_count([]),
                },
                'Appointments': {
                    'seed': len(seed_appts),
                    'all': appt_model.search_count([]),
                },
                'appt_states': state_counts,
                'doctors_with_appts': len(doctors_seen),
                'sample_patient_ids': seed_pats[:5].mapped('patient_id'),
                'sample_doctor_ids': seed_docs[:5].mapped('doctor_id'),
            }

        # Commit only after every write and verification check succeeded.
        env.cr.commit()
        print('[OK] Transaction committed successfully.')
        _print_summary(stats, verification, pre_counts)

    except (AccessError, UserError, ValidationError, RuntimeError, Exception) as exc:
        env.cr.rollback()
        print(f'\n[ROLLBACK] Transaction rolled back due to error: {exc}')
        raise


if 'env' not in globals():
    raise SystemExit(
        'This script must be run through Odoo shell:\n'
        '  /home/umair/odoo-19.0/odoo-bin shell '
        '-c /home/umair/odoo-19.0/debian/odoo.conf '
        '-d hospital_management --no-http '
        '< /home/umair/odoo-19.0/custom_addons/hospital_management/scripts/create_hospital_dummy_data.py'
    )

seed_hospital_data(env)
