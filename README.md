# pdf_extractor

A Python tool to extract structured data from Moroccan PDF files, including employee names, salaries, company , and gender prediction.

This script automatically scans a folder of PDFs, extracts tables using `pdfplumber`, cleans and normalizes the data, deduplicates entries, and produces a final CSV file.

---

## 🔧 Features

- Extracts tables from PDFs using **pdfplumber**
- Detects **Nom / Raison Sociale** automatically
- Cleans and normalizes text:
  - Accent removal  
  - Arabic-script removal  
  - Fix spacing and punctuation inconsistencies
- Parses and validates:
  - Salary values  
  - Number of declared days  
- Predicts gender based on Moroccan first names
- Table fallback: regex-based extraction when tables fail
- Recursive folder scanning
- Produces a consolidated UTF-8-SIG CSV output

---

## 📦 Requirements

- Python 3.8+
- Install dependencies:

```bash
pip install pdfplumber pandas
