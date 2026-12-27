"""Public demonstration PDF containing invented transactions only."""
import io


def example_pdf():
    from reportlab.pdfgen import canvas
    stream=io.BytesIO()
    pdf=canvas.Canvas(stream,pagesize=(900,650))
    pdf.setFont('Helvetica-Bold',17)
    pdf.drawString(30,610,'Statement Studio - fictional demonstration')
    pdf.setFont('Helvetica',10)
    pdf.drawString(30,586,'Account Holder: Example Trading (DEMO ONLY)')
    edges=[30,150,530,640,750,870]
    rows=[['Date','Particulars','Debit','Credit','Balance'],['','Opening Balance','','','1000.00 Cr'],['01/04/2025','Example customer receipt','','500.00','1500.00 Cr'],['02/04/2025','Example supplier payment','200.00','','1300.00 Cr']]
    y=550
    for row in rows:
        for x in edges:pdf.line(x,y,x,y-34)
        pdf.line(edges[0],y,edges[-1],y);pdf.line(edges[0],y-34,edges[-1],y-34)
        for i,value in enumerate(row):pdf.drawString(edges[i]+5,y-21,value)
        y-=34
    pdf.save()
    return stream.getvalue()
