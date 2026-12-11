"""
Génération des PDF : page de garde, attestation de signature et document signé
(visas et signatures apposés sur le PDF déposé, QR code de vérification en pied de chaque page).
"""
import io
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from pypdf import PdfReader, PdfWriter
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import Color, HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen import canvas

ARMOIRIES = Path(__file__).parent / "ressources" / "armoiries.png"
ENCRE, GRIS, VERT, LIGNE = HexColor("#16211c"), HexColor("#73847c"), HexColor("#0d6b4f"), HexColor("#dbe2de")
DRAPEAU = ["#1b2a5c", "#eeeeee", "#1a8a3c", "#f2c230", "#c8102e"]


def url_verification(code):
    return f"{settings.VERIFICATION_BASE_URL}{code}"


def dessiner_qr(c, valeur, x, y, taille):
    w = QrCodeWidget(valeur, barLevel="M")
    x0, y0, x1, y1 = w.getBounds()
    d = Drawing(taille, taille, transform=[taille / (x1 - x0), 0, 0, taille / (y1 - y0), 0, 0])
    d.add(w)
    renderPDF.draw(d, c, x, y)


def _fmt(dt):
    return timezone.localtime(dt).strftime("%d/%m/%Y à %H:%M") if dt else ""


def entete(c, largeur, hauteur):
    c.drawImage(ImageReader(str(ARMOIRIES)), 50, hauteur - 102, width=56, height=53, mask="auto")
    c.setFillColor(ENCRE)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(118, hauteur - 62, "RÉPUBLIQUE CENTRAFRICAINE")
    c.setFont("Helvetica", 8.5)
    c.setFillColor(GRIS)
    c.drawString(118, hauteur - 76, "Unité – Dignité – Travail")
    c.setFont("Helvetica", 10)
    c.setFillColor(ENCRE)
    c.drawString(118, hauteur - 92, "Ministère de la Santé et de la Population")
    w = (largeur - 100) / 5
    for i, coul in enumerate(DRAPEAU):
        c.setFillColor(HexColor(coul))
        c.rect(50 + i * w, hauteur - 114, w, 3, stroke=0, fill=1)
    return hauteur - 140


def lignes_tableau(c, lignes, x, y, largeur):
    for libelle, valeur in lignes:
        c.setFont("Helvetica", 9)
        c.setFillColor(GRIS)
        c.drawString(x, y, libelle)
        morceaux = simpleSplit(str(valeur), "Helvetica-Bold", 9.5, largeur - 130) or [""]
        c.setFont("Helvetica-Bold", 9.5)
        c.setFillColor(ENCRE)
        for i, m in enumerate(morceaux):
            c.drawString(x + 130, y - i * 12, m)
        y -= len(morceaux) * 12
        c.setStrokeColor(LIGNE)
        c.setLineWidth(0.5)
        c.line(x, y + 7, x + largeur, y + 7)
        y -= 8
    return y


def paragraphe(c, texte, x, y, largeur, police="Helvetica", taille=10, couleur=ENCRE, interligne=13):
    c.setFont(police, taille)
    c.setFillColor(couleur)
    for para in str(texte).split("\n"):
        for m in simpleSplit(para, police, taille, largeur) or [""]:
            c.drawString(x, y, m)
            y -= interligne
    return y


def _page_de_garde(c, doc, mention=None):
    L, H = A4
    y = entete(c, L, H)
    c.setFont("Helvetica-Bold", 16)
    c.setFillColor(ENCRE)
    for m in simpleSplit(doc.titre, "Helvetica-Bold", 16, L - 100):
        c.drawString(50, y, m)
        y -= 20
    y -= 8
    lignes = [("Référence", doc.reference), ("Service émetteur", doc.service.nom), ("Auteur", doc.auteur.nom_complet),
              ("Date", timezone.localtime(doc.cree_le).strftime("%d/%m/%Y"))]
    if doc.nature:
        lignes.append(("Nature", doc.get_nature_display()))
    lignes.append(("Niveau d'accès", doc.get_confidentialite_display()))
    if doc.nom_fichier:
        lignes.append(("Document principal", doc.nom_fichier))
    if doc.empreinte:
        lignes.append(("Empreinte SHA-256", doc.empreinte[:48] + "…"))
    y = lignes_tableau(c, lignes, 50, y, L - 100)
    if doc.note:
        y -= 6
        y = paragraphe(c, "Note de présentation", 50, y, L - 100, "Helvetica-Bold", 10, VERT, 14)
        y = paragraphe(c, doc.note, 50, y, L - 100)
    pjs = list(doc.pieces_jointes.all())
    if pjs:
        y -= 8
        y = paragraphe(c, "Pièces jointes", 50, y, L - 100, "Helvetica-Bold", 10, VERT, 14)
        for pj in pjs:
            y = paragraphe(c, f"•  {pj.nom}", 56, y, L - 110, taille=9.5)
    if mention:
        y -= 14
        paragraphe(c, mention, 50, y, L - 100, taille=9, couleur=GRIS, interligne=12)


def _page_attestation(c, circuit):
    L, H = A4
    doc = circuit.document
    etapes = list(circuit.etapes.select_related("signataire").order_by("ordre"))
    y = entete(c, L, H)
    c.setFont("Helvetica-Bold", 15)
    c.setFillColor(VERT)
    c.drawString(50, y, "ATTESTATION DE SIGNATURE ÉLECTRONIQUE")
    y -= 26
    dessiner_qr(c, url_verification(circuit.code), 415, y - 130, 130)
    c.setFont("Helvetica", 8)
    c.setFillColor(GRIS)
    c.drawString(428, y - 144, "Scannez pour vérifier")
    faites = [e for e in etapes if e.statut == "signe"]
    etat = {"signe": "Signé, circuit complet", "rejete": "Rejeté"}.get(circuit.etat, f"En cours ({len(faites)}/{len(etapes)} étapes)")
    y = lignes_tableau(c, [
        ("Document", doc.titre), ("Référence", doc.reference), ("Service émetteur", circuit.service.nom),
        ("Initié par", f"{circuit.initiateur.nom_complet}, le {timezone.localtime(circuit.cree_le):%d/%m/%Y}"),
        ("État", etat), ("Code de vérification", circuit.code), ("Empreinte SHA-256", (circuit.empreinte or "—")[:32] + "…"),
        ("Dernière action le", _fmt(max([e.date for e in etapes if e.date], default=circuit.cree_le))),
    ], 50, y, 350)
    y = min(y, 560) - 10
    c.setFont("Helvetica-Bold", 11)
    c.setFillColor(ENCRE)
    c.drawString(50, y, "Circuit de validation et de signature")
    y -= 12
    x, bw, bh = 50, 243, 104
    for e in etapes:
        if y - bh < 125:
            break
        c.setStrokeColor(LIGNE)
        c.setFillColor(white)
        c.rect(x, y - bh, bw, bh, stroke=1, fill=1)
        c.setFillColor(ENCRE)
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(x + 8, y - 16, e.signataire.nom_complet[:45])
        c.setFont("Helvetica", 7.5)
        c.setFillColor(GRIS)
        c.drawString(x + 8, y - 28, f"{e.get_action_display()} · {e.signataire.poste}"[:60])
        if e.statut == "signe":
            if e.image_signature:
                try:
                    with e.image_signature.open("rb") as f:
                        img = ImageReader(io.BytesIO(f.read()))
                    iw, ih = img.getSize()
                    k = min(150 / iw, 44 / ih)
                    c.drawImage(img, x + 8, y - 80, width=iw * k, height=ih * k, mask="auto")
                except Exception:
                    pass
            else:
                c.setFont("Helvetica", 9)
                c.setFillColor(VERT)
                c.drawString(x + 8, y - 60, (f"« {e.observation[:40]} »" if e.observation else "Visé"))
            c.setFont("Helvetica", 8)
            c.setFillColor(ENCRE)
            c.drawString(x + 8, y - 96, f"{'Visé' if e.action == 'visa' else 'Signé'} le {_fmt(e.date)}")
        else:
            c.setFont("Helvetica", 9)
            c.setFillColor(HexColor("#b3261e") if e.statut == "rejete" else GRIS)
            c.drawString(x + 8, y - 60, f"Rejeté le {_fmt(e.date)}" if e.statut == "rejete" else e.get_statut_display())
        if x == 50:
            x = 50 + bw + 9
        else:
            x, y = 50, y - bh - 9
    paragraphe(c, "Vérification : scannez le QR code ou saisissez le code dans l'ERP MSP (menu « Vérifier un document »). "
                  "L'empreinte SHA-256 permet de contrôler que le fichier n'a pas été modifié après signature.",
               50, 112, 330, taille=7.5, couleur=GRIS, interligne=10)


def _pied(c, circuit, largeur):
    t = 52
    c.setFillColor(Color(1, 1, 1, alpha=0.9))
    c.rect(largeur - t - 262, 8, t + 256, t + 6, stroke=0, fill=1)
    dessiner_qr(c, url_verification(circuit.code), largeur - t - 10, 11, t)
    c.setFillColor(VERT)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(largeur - t - 254, 46, "Document signé électroniquement" if circuit.etat == "signe" else "Circuit de signature en cours")
    c.setFillColor(ENCRE)
    c.setFont("Helvetica", 8)
    c.drawString(largeur - t - 254, 34, f"Code de vérification : {circuit.code}")
    c.setFillColor(GRIS)
    c.setFont("Helvetica", 7)
    c.drawString(largeur - t - 254, 22, "Vérifiable dans l'ERP MSP, menu « Vérifier un document »")


def _calque_pied(circuit, largeur, hauteur):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(largeur, hauteur))
    _pied(c, circuit, largeur)
    c.save()
    return PdfReader(io.BytesIO(buf.getvalue())).pages[0]


def pdf_page_de_garde(doc, mention="Document généré par l'ERP MSP : l'original n'a pas de fichier associé."):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(doc.titre)
    _page_de_garde(c, doc, mention)
    c.save()
    return buf.getvalue()


# ---------- Visas et signatures apposés sur le PDF déposé ----------

def _image_rognee(champ):
    """Image de signature sans ses marges vides (fond transparent ou blanc)."""
    from PIL import Image
    with champ.open("rb") as f:
        im = Image.open(io.BytesIO(f.read())).convert("RGBA")
    masque = im.convert("L").point(lambda v: 255 if v < 215 else 0)
    alpha = im.getchannel("A").point(lambda v: 255 if v > 20 else 0)
    from PIL import ImageChops
    boite = ImageChops.multiply(masque, alpha).getbbox()
    if boite:
        m = 4
        im = im.crop((max(0, boite[0] - m), max(0, boite[1] - m), min(im.width, boite[2] + m), min(im.height, boite[3] + m)))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return ImageReader(buf), im.width, im.height


def _emplacements(circuit, nb_pages):
    """Étapes validées avec leur emplacement ; celles sans emplacement choisi sont rangées en bas de la dernière page."""
    etapes = [e for e in circuit.etapes.select_related("signataire").order_by("ordre") if e.statut == "signe"]
    res, ks, kv = [], 0, 0
    for e in etapes:
        if e.page_signature and e.pos_x is not None and e.pos_y is not None:
            page, x, y, w = min(e.page_signature, nb_pages), e.pos_x, e.pos_y, e.largeur or (0.2 if e.action == "visa" else 0.28)
        elif e.action == "visa":
            page, x, y, w = nb_pages, 0.06 + 0.22 * (kv % 4), 0.80 - 0.07 * (kv // 4), 0.2
            kv += 1
        else:
            page, x, y, w = nb_pages, 0.62 - 0.3 * (ks % 2), 0.62 - 0.16 * (ks // 2), 0.28
            ks += 1
        res.append((e, page, x, y, w))
    return res


def _dessiner_bloc(c, e, x0, haut, wpt):
    """Dessine un visa ou une signature : x0 = bord gauche, haut = bord haut (points PDF)."""
    fs = max(5.5, min(8.0, wpt * 0.05))
    quand = timezone.localtime(e.date).strftime("%d/%m/%Y à %H:%M") if e.date else ""
    if e.action == "visa":
        h = wpt * 0.32
        c.setStrokeColor(VERT)
        c.setFillColor(Color(1, 1, 1, alpha=0.85))
        c.setLineWidth(1)
        c.roundRect(x0, haut - h, wpt, h, 3, stroke=1, fill=1)
        c.setFillColor(VERT)
        t = h / 4.2
        c.setFont("Helvetica-Bold", t * 1.15)
        c.drawCentredString(x0 + wpt / 2, haut - t * 1.35, "VISA")
        c.setFont("Helvetica", t * 0.85)
        nom = e.signataire.nom_complet
        while c.stringWidth(nom, "Helvetica", t * 0.85) > wpt - 6 and len(nom) > 4:
            nom = nom[:-2]
        c.drawCentredString(x0 + wpt / 2, haut - t * 2.45, nom)
        c.drawCentredString(x0 + wpt / 2, haut - t * 3.5, f"le {quand}")
        return
    ih = wpt * 0.35
    if e.image_signature:
        try:
            img, iw0, ih0 = _image_rognee(e.image_signature)
            ih = wpt * ih0 / iw0
            if ih > wpt * 0.6:  # signature très haute : on limite la hauteur
                ih = wpt * 0.6
                c.drawImage(img, x0, haut - ih, width=ih * iw0 / ih0, height=ih, mask="auto")
            else:
                c.drawImage(img, x0, haut - ih, width=wpt, height=ih, mask="auto")
        except Exception:
            pass
    y = haut - ih - fs * 1.2
    c.setFillColor(ENCRE)
    c.setFont("Helvetica-Bold", fs)
    c.drawString(x0, y, e.signataire.nom_complet[:60])
    c.setFillColor(GRIS)
    c.setFont("Helvetica", fs * 0.9)
    poste = e.signataire.poste or ""
    while poste and c.stringWidth(poste, "Helvetica", fs * 0.9) > max(wpt, 150):
        poste = poste[:-2]
    if poste:
        y -= fs * 1.1
        c.drawString(x0, y, poste)
    y -= fs * 1.1
    c.drawString(x0, y, f"Signé le {quand}")


def _calque_signatures(blocs, largeur, hauteur):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(largeur, hauteur))
    for e, x, y, w in blocs:
        _dessiner_bloc(c, e, x * largeur, hauteur - y * hauteur, w * largeur)
    c.save()
    return PdfReader(io.BytesIO(buf.getvalue())).pages[0]


def _lire_original(doc):
    if not (doc.fichier and doc.type_fichier == "PDF"):
        return None
    try:
        with doc.fichier.open("rb") as f:
            lecteur = PdfReader(io.BytesIO(f.read()))
        if lecteur.is_encrypted:
            lecteur.decrypt("")
        len(lecteur.pages)
        return lecteur
    except Exception:
        return None


def _apposer(sortie, circuit, nb):
    """Appose visas et signatures sur les nb premières pages de sortie (les pages du document déposé)."""
    par_page = {}
    for e, page, x, y, w in _emplacements(circuit, nb):
        par_page.setdefault(page, []).append((e, x, y, w))
    for num, blocs in par_page.items():
        page = sortie.pages[num - 1]
        boite = page.cropbox
        l, h = float(boite.width), float(boite.height)
        page.merge_translated_page(_calque_signatures(blocs, l, h), float(boite.left), float(boite.bottom))


def _hauteur(action, w, ratio):
    """Hauteur approximative d'un bloc, en fraction de la hauteur de page (ratio = largeur / hauteur)."""
    return w * ratio * (0.32 if action == "visa" else 0.6) + (0 if action == "visa" else 0.045)


CANDIDATS = {
    "signature": [(0.58, 0.64), (0.08, 0.64), (0.58, 0.47), (0.08, 0.47), (0.58, 0.30), (0.08, 0.30), (0.33, 0.12)],
    "visa": [(0.06, 0.80), (0.30, 0.80), (0.54, 0.80), (0.06, 0.73), (0.30, 0.73), (0.54, 0.73), (0.06, 0.12), (0.30, 0.12)],
}


def emplacement_libre(circuit, action, nb_pages, ratio):
    """Premier emplacement de la dernière page qui ne chevauche aucun visa ni signature déjà apposé."""
    w = 0.2 if action == "visa" else 0.28
    h = _hauteur(action, w, ratio)
    pris = [(x, y, ww, _hauteur(e.action, ww, ratio)) for e, page, x, y, ww in _emplacements(circuit, nb_pages) if page == nb_pages]
    for x, y in CANDIDATS[action]:
        if all(x + w <= px or px + pw <= x or y + h <= py or py + ph <= y for px, py, pw, ph in pris):
            return nb_pages, x, y
    return nb_pages, *CANDIDATS[action][0]


def _mention_non_pdf(doc):
    return (f"Le document principal ({doc.nom_fichier}) n'est pas un PDF : téléchargez-le séparément. "
            "Cette page et l'attestation en certifient l'empreinte.") if doc.fichier else None


def pdf_apercu(circuit):
    """
    Le document sur lequel visas et signatures sont apposés, avec ceux déjà donnés, sans pied ni attestation :
    le PDF déposé, ou à défaut la page de garde générée.
    """
    doc = circuit.document
    lecteur = _lire_original(doc)
    if lecteur is None:
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        _page_de_garde(c, doc, _mention_non_pdf(doc))
        c.save()
        lecteur = PdfReader(io.BytesIO(buf.getvalue()))
    sortie = PdfWriter()
    for p in lecteur.pages:
        sortie.add_page(p)
    _apposer(sortie, circuit, len(lecteur.pages))
    out = io.BytesIO()
    sortie.write(out)
    derniere = sortie.pages[-1].cropbox
    return out.getvalue(), len(lecteur.pages), float(derniere.width) / float(derniere.height)


def pdf_signe(circuit, inclure_original=True):
    """
    PDF du document signé :
      - si l'original est un PDF : les visas et signatures sont apposés à l'emplacement choisi par chaque signataire,
        chaque page reçoit le QR code en pied de page, puis l'attestation est ajoutée ;
      - sinon : page de garde + attestation.
    """
    doc = circuit.document
    sortie = PdfWriter()
    lecteur = _lire_original(doc) if inclure_original else None
    original = lecteur is not None
    if original:
        for p in lecteur.pages:
            sortie.add_page(p)
        _apposer(sortie, circuit, len(lecteur.pages))
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    if not original and inclure_original:
        _page_de_garde(c, doc, _mention_non_pdf(doc))
        c.showPage()
    _page_attestation(c, circuit)
    c.save()
    for p in PdfReader(io.BytesIO(buf.getvalue())).pages:
        sortie.add_page(p)
    if not original and inclure_original:
        _apposer(sortie, circuit, 1)  # pas de PDF déposé : visas et signatures sur la page de garde
    for page in sortie.pages:
        boite = page.cropbox
        page.merge_translated_page(_calque_pied(circuit, float(boite.width), float(boite.height)), float(boite.left), float(boite.bottom))
    sortie.add_metadata({"/Title": doc.titre, "/Author": "Ministère de la Santé et de la Population",
                         "/Subject": f"Code de vérification {circuit.code}", "/Producer": "ERP MSP"})
    out = io.BytesIO()
    sortie.write(out)
    return out.getvalue()
