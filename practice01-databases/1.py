from pathlib import Path
import re
import ipaddress
import time

started = time.perf_counter()

base_dir = Path(__file__).resolve().parent
input_path = base_dir / "file3.txt"
output_path = base_dir / "incident_map.txt"

# Сигнатуры и правила предварительной оценки.
rules = [
    {
        "pattern": r"bad allocation|bad_alloc|out of memory",
        "type": "Возможный DoS при чрезмерном выделении памяти",
        "cwe": "CWE-789, гипотеза",
        "priority": "Средний",
        "action": "Проверить размеры выделяемой памяти и ограничения ввода.",
    },
    {
        "pattern": r"permission denied|access denied",
        "type": "Сообщение об отказе в доступе",
        "cwe": "Не определен по строке",
        "priority": "Низкий",
        "action": "Проверить права доступа. Отказ может быть штатной защитой.",
    },
    {
        "pattern": r"\bLoadLibrary(?:Ex)?[AW]?\b",
        "type": "Возможный DLL Hijacking при небезопасном поиске DLL",
        "cwe": "CWE-426, гипотеза",
        "priority": "Средний",
        "action": "Проверить пути, флаги загрузки DLL и контроль над ними.",
    },
    {
        "pattern": r"\bkernel32\.dll\b",
        "type": "Упоминание системной библиотеки Windows",
        "cwe": "Не определен по строке",
        "priority": "Информационный",
        "action": "Само название DLL не указывает на уязвимость.",
    },
    {
        "pattern": r"\b[\w.-]+\.pdb\b",
        "type": "Возможное раскрытие сведений о сборке",
        "cwe": "Не определен по строке",
        "priority": "Низкий",
        "action": "Проверить наличие внутренних путей и имен в строке.",
    },
]

for rule in rules:
    rule["regex"] = re.compile(rule["pattern"], re.IGNORECASE)

# Учебный локальный каталог CVE.
# Проверяем название библиотеки и версию, а не общие слова об ошибках.
cve_catalog = [
    {
        "pattern": r"\bcpp-httplib[ /:=_-]+v?(\d+\.\d+\.\d+)\b",
        "fixed": (0, 27, 0),
        "id": "CVE-2025-66570",
        "cwe": "CWE-290, CWE-345, CWE-807",
        "type": "Подмена метаданных HTTP, возможный обход авторизации",
        "source": "https://nvd.nist.gov/vuln/detail/CVE-2025-66570",
    },
]

try:
    lines = input_path.read_text(encoding="utf-8").splitlines()
except (OSError, UnicodeError) as error:
    raise SystemExit(f"Ошибка чтения: {error}")

findings = []
cve_candidates = 0

def add(number, text, kind, cwe, priority, action, cve="Не установлен"):
    findings.append({
        "line": number,
        "text": text,
        "type": kind,
        "cwe": cwe,
        "cve": cve,
        "priority": priority,
        "action": action,
    })

for number, raw in enumerate(lines, start=1):
    # Заменяем непечатаемые символы и нормализуем пробелы.
    text = "".join(
        char if char.isprintable() and char != "\ufffd" else " "
        for char in raw
    )
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        continue

    # Одна строка может соответствовать нескольким правилам.
    for rule in rules:
        if rule["regex"].search(text):
            add(number, text, rule["type"], rule["cwe"],
                rule["priority"], rule["action"])

    # Извлекаем URL и проверяем корректность найденных IPv4.
    urls = re.findall(r"https?://[^\s<>\"']+", text, re.IGNORECASE)
    ips = []
    for candidate in re.findall(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])", text):
        try:
            ips.append(str(ipaddress.IPv4Address(candidate)))
        except ipaddress.AddressValueError:
            pass

    addresses = sorted(set(urls + ips))
    if addresses:
        add(
            number, text,
            "Сетевые адреса-кандидаты: " + ", ".join(addresses),
            "Не определен по строке", "Информационный",
            "Проверить назначение адресов. IPv4 может оказаться номером версии.",
        )

    # Ищем явное сочетание названия библиотеки и версии.
    for entry in cve_catalog:
        match = re.search(entry["pattern"], text, re.IGNORECASE)
        if match:
            version = tuple(map(int, match.group(1).split(".")))
            if version < entry["fixed"]:
                cve_candidates += 1
                add(
                    number, text, entry["type"], entry["cwe"],
                    "Высокий",
                    "Подтвердить компонент, версию и условия применимости. "
                    "Исправлено в 0.27.0. Источник: " + entry["source"],
                    entry["id"] + ", кандидат на проверку",
                )

elapsed = time.perf_counter() - started

report = [
    "КАРТА ПОТЕНЦИАЛЬНЫХ ИНЦИДЕНТОВ ИБ",
    f"Исходный файл: {input_path.name}",
    f"Исходных строк: {len(lines)}",
    f"Совпадений с правилами: {len(findings)}",
    f"Кандидатов CVE: {cve_candidates}",
    f"Время чтения и анализа: {elapsed:.4f} с",
    "",
    "Находки являются эвристическими и требуют проверки.",
    "Приоритет задает порядок проверки, а не подтвержденную критичность.",
    "Сетевые адреса не считаются подтвержденными IOC.",
]

for index, item in enumerate(findings, start=1):
    report.extend([
        "",
        f"=== Находка {index} ===",
        f"Строка {item['line']}: {item['text']}",
        f"Потенциальный риск / наблюдение: {item['type']}",
        f"CWE: {item['cwe']}",
        f"CVE: {item['cve']}",
        f"Приоритет проверки: {item['priority']}",
        f"Рекомендация: {item['action']}",
    ])

if not findings:
    report.append("\nСовпадений с заданными правилами не найдено.")

if not cve_candidates:
    report.append(
        "\nКандидаты CVE по встроенному правилу не найдены. "
        "Это не означает отсутствия других уязвимостей."
    )

try:
    output_path.write_text("\n".join(report) + "\n", encoding="utf-8")
except OSError as error:
    raise SystemExit(f"Ошибка сохранения: {error}")

print("\n".join(report[:7]))
print(f"Отчет сохранен: {output_path}")

