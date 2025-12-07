import os, re, unicodedata, argparse, glob
import pdfplumber
import pandas as pd
from typing import Optional, List

# -----------------------------
# Arabic removal and parsing helpers
# -----------------------------
ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]+")

def norm_spaces(s: str) -> str:
    return " ".join((s or "").split())

def remove_arabic(text: str) -> str:
    return ARABIC_RE.sub("", text or "").strip()

def strip_accents(s: str) -> str:
    if not s:
        return s
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))

def normalize_name_token(s: str) -> str:
    s = strip_accents(s or "")
    s = s.replace("’", "'").replace("`", "'").replace("´", "'")
    s = s.replace("-", " ").strip().lower()
    return norm_spaces(s)

def clean_company_name(raw: str) -> str:
    if not raw:
        return ""
    s = remove_arabic(raw)
    if ":" in s:
        s = s.split(":")[0]
    s = norm_spaces(s).rstrip(" -:/|")
    return s

def parse_salary(val: str) -> Optional[float]:
    if not val:
        return None
    s = str(val).strip().replace("\u00A0", " ")
    s = s.replace(" ", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None

def parse_days(val: str) -> Optional[int]:
    try:
        d = int(str(val).strip())
        return d if 0 <= d <= 31 else None
    except:
        return None

def is_probable_id_number(x: float) -> bool:
    if x is None or x < 0:
        return False
    if float(x).is_integer():
        n = int(x)
        return 10_000_000 <= n <= 999_999_999_999  # 8..12 digits
    return False

SALARY_MIN = 100.0
SALARY_MAX = 1_000_000.0

def is_valid_salary(x: Optional[float]) -> bool:
    return x is not None and (SALARY_MIN <= x <= SALARY_MAX) and (not is_probable_id_number(x))

def detect_company_name(text: str) -> Optional[str]:
    if not text:
        return None
    pats = [
        r"Nom/Raison Sociale\s*:\s*(.+)",
        r"Raison Sociale\s*:\s*(.+)",
        r"Nom\s*/\s*Raison\s*Sociale\s*:\s*(.+)",
    ]
    for p in pats:
        m = re.search(p, text, flags=re.IGNORECASE)
        if m:
            comp = norm_spaces(m.group(1))
            comp = re.split(r"(Adresse|Période|Periode|Numéro|Numero|FILE|ICE)\s*:", comp, maxsplit=1)[0].strip()
            return clean_company_name(comp)
    return None

# -----------------------------
# Moroccan name lists + gender
# -----------------------------
FEMALE_NAMES = {
    "fatima","fatimazahra","khadija","aicha","zineb","zainab","salma","imane","iman",
    "amal","asma","asmae","samira","sana","sanaa","sanae","hajar","mariam","maryam",
    "sara","sarah","ikram","ikrame","raja","rajae","kawtar","wafae","hanane","siham",
    "naima","jamila","zahra","najat","nora","noura","nawal","oumaima","oumima",
    "oumayma","ilham","hiba","sabah","karima","khouloud","khadidja","badia","basma",
    "dounia","dunia","ghita","ghizlane","chama","chaima","chaimaa","mounia","mounira",
    "latifa","hayat","majda","najwa","najoua","yousra","yusra","farah","saadia",
    "saida","rabab","rahma","yasmine","yasmin","yasmina","salima","soumaya","soumayya",
    "soukaina","soukayna","sokaina","soukina","houda","salwa","safa","safia","rim",
    "assia","souhaila","samia","ghada","meryem","meriem"
}
MALE_NAMES = {
    "mohamed","mohammed","mohammad","muhammad","mohamedamine","amine","amin",
    "ahmed","youssef","yusuf","yassine","yassin","anass","anas","hamza","ali",
    "reda","rida","mehdi","ayoub","abdellah","abdallah","othmane","othman","osmane",
    "rachid","said","saeed","hicham","karim","ismail","khalid","nabil","adil","adnane",
    "adnan","abdelilah","abdelkader","abdelaziz","abdelatif","abdelrahman","abderrahman",
    "abderrahim","abdelhamid","abdelhadi","mustapha","mostafa","moustapha","mounir",
    "zouhair","zakaria","hassan","hassane","hussein","houcine","younes","youcef",
    "walid","bilal","omar","brahim","ibrahim","saad","taha","nawfal","noufel",
    "noureddine","jamal","kamal","kamel","yacine","yacoub","yassir","yasser",
    "achraf","soufiane","sofiane","mohssine","issam"
}
SURNAME_PARTICLES = {"el","al","ben","bennani","bent","ait","ibn","oulad","ouloud","oulid"}

def extract_prenom_from_fullname(fullname: str) -> str:
    tokens_original = norm_spaces(fullname).split()
    if not tokens_original:
        return ""
    tokens_norm = [normalize_name_token(t) for t in tokens_original]
    idx = 1  # second token by default
    if tokens_norm and tokens_norm[0] in SURNAME_PARTICLES:
        idx = 2
    if idx < len(tokens_norm) and tokens_norm[idx] in SURNAME_PARTICLES:
        idx += 1
    if idx >= len(tokens_original):
        idx = max(0, len(tokens_original) - 1)
    prenom = tokens_original[idx]
    return prenom.split("-")[0]

def predict_gender_from_prenom(prenom: str) -> str:
    p = normalize_name_token(prenom)
    if not p:
        return ""
    p_joined = p.replace(" ", "")
    if p in FEMALE_NAMES or p_joined in FEMALE_NAMES:
        return "Femme"
    if p in MALE_NAMES or p_joined in MALE_NAMES:
        return "Homme"
    if p.endswith("a") and p not in MALE_NAMES:
        return "Femme"
    return ""

# -----------------------------
# Table extraction (version-safe)
# -----------------------------
LATTICE_SETTINGS = {"vertical_strategy": "lines", "horizontal_strategy": "lines"}
STREAM_SETTINGS  = {"vertical_strategy": "text",  "horizontal_strategy": "text"}
LINE_FALLBACK_RE = re.compile(
    r"^\s*(\d{6,})\s+([A-ZÀÂÄÇÉÈÊËÎÏÔÖÙÛÜŸ'’\- ]+?)\s+(\d{1,2})\s+([\d\s.,]+)\s*$"
)

def best_salary_from_cells(cells: List[str]) -> Optional[float]:
    candidates = []
    for i, cell in enumerate(cells):
        x = parse_salary(cell)
        if is_valid_salary(x):
            has_dec = ("." in str(cell)) or ("," in str(cell))
            candidates.append((i, x, has_dec))
    if not candidates:
        return None
    # prefer those with decimal mark, and among them the rightmost
    candidates.sort(key=lambda t: (t[2], t[0]), reverse=True)
    return candidates[0][1]

def extract_rows_from_pdf(pdf_path: str) -> pd.DataFrame:
    rows = []
    company_name = ""
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            comp = detect_company_name(text)
            if comp:
                company_name = comp

            try:
                tables = page.extract_tables(table_settings=LATTICE_SETTINGS) or []
            except TypeError:
                tables = page.extract_tables(table_settings={"vertical_strategy": "lines", "horizontal_strategy": "lines"}) or []
            if not tables:
                try:
                    tables = page.extract_tables(table_settings=STREAM_SETTINGS) or []
                except TypeError:
                    tables = page.extract_tables(table_settings={"vertical_strategy": "text", "horizontal_strategy": "text"}) or []

            for tbl in tables:
                norm_tbl = [[norm_spaces(c) if c is not None else "" for c in row] for row in tbl]
                start_idx = 1 if (norm_tbl and any("nom" in (cell or "").lower() for cell in norm_tbl[0])) else 0
                for row in norm_tbl[start_idx:]:
                    if not any(cell.strip() for cell in row):
                        continue
                    name_val = None
                    days_val = None
                    for cell in row:
                        if name_val is None and re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ'’\- ]{3,}", cell or ""):
                            name_val = norm_spaces(cell).title()
                        if days_val is None:
                            d = parse_days(cell)
                            if d is not None:
                                days_val = d
                    sal_val = best_salary_from_cells(row)
                    if name_val and days_val is not None and is_valid_salary(sal_val):
                        rows.append({
                            "Nom et prénom": name_val,
                            "Nombre de jours": days_val,
                            "Salaire déclaré (en DHs)": sal_val,
                            "Nom/Raison Sociale": company_name,
                            "Source PDF": os.path.basename(pdf_path),
                        })

            for raw_line in (text.splitlines() if text else []):
                m = LINE_FALLBACK_RE.match(norm_spaces(raw_line))
                if m:
                    name = norm_spaces(m.group(2)).title()
                    jours = int(m.group(3))
                    salaire = parse_salary(m.group(4))
                    if is_valid_salary(salaire):
                        rows.append({
                            "Nom et prénom": name,
                            "Nombre de jours": jours,
                            "Salaire déclaré (en DHs)": salaire,
                            "Nom/Raison Sociale": company_name,
                            "Source PDF": os.path.basename(pdf_path),
                        })

    df = pd.DataFrame(rows)
    if df.empty:
        return df
    # clean company field and drop invalid salaries just in case
    df["Nom/Raison Sociale"] = df["Nom/Raison Sociale"].map(clean_company_name)
    df = df[df["Salaire déclaré (en DHs)"].apply(is_valid_salary)]
    # dedupe within each file: keep the smallest valid salary per (name, days, company)
    df = (df.sort_values(["Nom et prénom", "Nombre de jours", "Nom/Raison Sociale", "Salaire déclaré (en DHs)"])
            .groupby(["Nom et prénom", "Nombre de jours", "Nom/Raison Sociale", "Source PDF"], as_index=False)
            .first())
    # predict gender
    df["genre"] = df["Nom et prénom"].apply(lambda full: predict_gender_from_prenom(extract_prenom_from_fullname(full)))
    # order columns
    df = df[["Nom et prénom", "Nombre de jours", "Salaire déclaré (en DHs)", "Nom/Raison Sociale", "genre", "Source PDF"]]
    return df

# -----------------------------
# Folder walker
# -----------------------------
def collect_pdfs(folder: str, recursive: bool) -> List[str]:
    pattern = "**/*.pdf" if recursive else "*.pdf"
    paths = glob.glob(os.path.join(folder, pattern), recursive=recursive)
    # keep only readable files
    return [p for p in paths if os.path.isfile(p)]

def main():
    ap = argparse.ArgumentParser(description="Extract FILE-like tables from a folder of PDFs")
    ap.add_argument("--input", "-i", required=True, help="Folder containing PDF files")
    ap.add_argument("--output", "-o", default="FILE_extrait_all.csv", help="Output CSV path")
    ap.add_argument("--recursive", "-r", action="store_true", help="Recurse into subfolders")
    args = ap.parse_args()

    pdfs = collect_pdfs(args.input, args.recursive)
    if not pdfs:
        print("No PDF files found.")
        return

    all_frames = []
    for idx, pdf in enumerate(pdfs, 1):
        try:
            print(f"[{idx}/{len(pdfs)}] Processing: {pdf}")
            df = extract_rows_from_pdf(pdf)
            if not df.empty:
                all_frames.append(df)
        except Exception as e:
            print(f"Error on {pdf}: {e}")

    if not all_frames:
        print("No data extracted from any PDF.")
        return

    final_df = pd.concat(all_frames, ignore_index=True)
    # global dedupe across files
    final_df = (final_df.sort_values(["Nom et prénom", "Nombre de jours", "Nom/Raison Sociale", "Salaire déclaré (en DHs)"])
                .drop_duplicates(subset=["Nom et prénom", "Nombre de jours", "Nom/Raison Sociale", "Source PDF"], keep="first"))

    final_df.to_csv(args.output, index=False, encoding="utf-8-sig")
    print(f"Done. Saved {len(final_df)} rows to {args.output}")

if __name__ == "__main__":
    main()
