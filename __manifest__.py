# Part of Hospital Management. See LICENSE file for full copyright and licensing details.

{
    'name': 'Hospital Management',
    'version': '19.0.1.0.0',
    'category': 'Healthcare',
    'summary': 'Basic Hospital Management System for Odoo 19 Community',
    'description': """
Hospital_Base (hospital_management)
===================================
Core Hospital Management module providing:
- Patient management with automatic PAT0001-style registration IDs
- Doctor management with automatic DOC0001-style registration IDs
- Department management
- Appointment management with workflow states and exact-timestamp double-booking validation
- Role-based security groups (Hospital User and Hospital Manager)
    """,
    'depends': ['base', 'web'],
    'external_dependencies': {
        'python': ['langgraph', 'langchain_google_genai', 'dotenv', 'pydantic'],
    },
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'views/department_views.xml',
        'views/patient_views.xml',
        'views/doctor_views.xml',
        'views/appointment_views.xml',
        'views/ai_assistant_views.xml',
        'views/hospital_menus.xml',
    ],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
