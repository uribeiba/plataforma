from django.template.loader import render_to_string
from django.http import HttpResponse
from weasyprint import HTML

def render_pdf_from_template(template_name: str, context: dict, filename: str = "pasaje.pdf"):
    html_string = render_to_string(template_name, context)
    pdf_bytes = HTML(string=html_string).write_pdf()

    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="{filename}"'
    return resp
