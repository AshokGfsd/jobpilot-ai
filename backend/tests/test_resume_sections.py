from app.resume_sections import extract_profile
from app.schemas import ProfileInput

# Synthetic fixture reproducing the supplied PDF's layout, not its private contents.
TEXT = """Example Candidate
9876543210 | candidate@example.org | github.com/example-dev | linkedin.com/in/example-dev
SUMMARY
Full Stack Developer building production SaaS platforms,
secure APIs and payment integrations.
SKILLS
Languages: JavaScript, Python, HTML, CSS     Frontend: React.js, Redux, Bootstrap, Formik, Socket.io Client     Backend: Node.js,
Express.js, Knex, JWT, bcrypt, Socket.io, Nodemailer, gRPC, Zod
Databases: MySQL, MongoDB     Payments: Razorpay, Stripe, PayPal     Tools: Git, Postman, Cloudinary, Puppeteer, Winston, Multer,
Google OAuth
EXPERIENCE
Full Stack Developer | Example Company       Nov 2024 – Present
• Built three production SaaS products, delivering REST API endpoints
across billing and commerce.
• Maintained schema validation and structured logging.
PROJECTS
Billing & Project Management SaaS | Node.js, Express, MySQL, Knex, Socket.io, Razorpay, Stripe,
PayPal, gRPC
• Architected a multi-tenant backend.
• Implemented authentication and subscription billing.
CRM & Lead Management SaaS | Node.js, Express, MySQL, Knex, Socket.io, node-schedule, Nodemailer
• Built a CRM backend.
• Implemented webhook registration.
Commerce Platform | Node.js, Express, MySQL, Stripe, Cloudinary, Socket.io, Google OAuth
• Implemented payments.
• Enabled real-time order tracking.
EDUCATION
Example College | B.E. Mechanical Engineering | CGPA: 7.532017 – 2021
CERTIFICATIONS
Full Stack Development – Example InstituteApr 2024 – Jun 2024
"""


def test_sectioned_profile_with_wrapped_headers_and_glued_dates():
    p,warnings = extract_profile(TEXT)
    assert p["name"] == "Example Candidate"
    assert p["phone"] == "9876543210"
    assert p["email"] == "candidate@example.org"
    assert p["github"] == "https://github.com/example-dev"
    assert p["linkedin"] == "https://linkedin.com/in/example-dev"
    assert p["summary"].endswith("secure APIs and payment integrations.")
    assert len(p["skills"]) == 30
    assert p["skill_categories"]["Programming languages"] == ["JavaScript","Python","HTML","CSS"]
    assert p["skill_categories"]["Frontend"][-1] == "Socket.io Client"
    assert p["skill_categories"]["Tools"][-1] == "Google OAuth"
    assert "languages" not in p
    assert p["experience"][0]["company"] == "Example Company"
    assert p["experience"][0]["start_date"] == "Nov 2024"
    assert p["experience"][0]["end_date"] == "Present"
    assert "endpoints across billing" in p["experience"][0]["description"]
    assert len(p["projects"]) == 3
    assert p["projects"][0]["technologies"][-2:] == ["PayPal","gRPC"]
    assert p["projects"][2]["description"].count("•") == 2
    assert p["education"][0]["institution"] == "Example College"
    assert p["education"][0]["degree"] == "B.E. Mechanical Engineering"
    assert p["education"][0]["gpa"] == "7.53"
    assert p["education"][0]["start_date"] == "2017"
    assert p["education"][0]["end_date"] == "2021"
    assert p["certifications"][0]["issuer"] == "Example Institute"
    assert p["certifications"][0]["start_date"] == "Apr 2024"
    assert p["certifications"][0]["end_date"] == "Jun 2024"
    assert not warnings
    ProfileInput(data=p,base_version=0)


def test_explicit_skills_do_not_infer_unlisted_claims():
    p,warnings = extract_profile("Example Candidate\nSKILLS\nBackend: Node.js, Express.js\nSUMMARY\nInterested in Python",["Python"])
    assert p["skills"] == ["Node.js","Express.js"]
    assert "experience_years" not in p


def test_fallback_and_uncertain_records():
    p,warnings = extract_profile("Example Candidate\nWork experience\nSoftware Developer\n• Built APIs.",["Python"])
    assert p["skills"] == ["Python"]
    assert "company" not in p["experience"][0]
    assert any("skills section" in w for w in warnings)
    assert any("experience" in w for w in warnings)
