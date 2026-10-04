from datetime import datetime, timedelta

from dolores import aprender, charla, diario, global_memory, recordatorios
from dolores.intents import Intent, parse

AHORA = datetime(2026, 10, 4, 16, 55)  # un domingo


def test_parsear_cuando_y_que():
    cuando, que = recordatorios.parsear("mañana a las nueve que llame al médico", AHORA)
    assert cuando == datetime(2026, 10, 5, 9, 0) and que == "llame al médico"
    cuando, que = recordatorios.parsear("en dos horas que saque la ropa", AHORA)
    assert cuando == AHORA + timedelta(hours=2) and que == "saque la ropa"
    cuando, _ = recordatorios.parsear("el viernes a las 18:30 comprar pan", AHORA)
    assert cuando == datetime(2026, 10, 9, 18, 30)
    cuando, _ = recordatorios.parsear("hoy a las 8 de la noche tomar la pastilla", AHORA)
    assert cuando == datetime(2026, 10, 4, 20, 0)
    cuando, que = recordatorios.parsear("pasado mañana a la mañana ir al banco", AHORA)
    assert cuando == datetime(2026, 10, 6, 9, 0) and que == "ir al banco"
    assert recordatorios.parsear("comprar pan", AHORA) is None  # sin tiempo no hay recordatorio


def test_recordatorios_se_guardan_y_vencen(tmp_path, monkeypatch):
    monkeypatch.setattr(recordatorios, "PATH", tmp_path / "r.json")
    recordatorios.crear(AHORA + timedelta(minutes=5), "uno")
    recordatorios.crear(AHORA + timedelta(days=1), "dos")
    assert [d["texto"] for d in recordatorios.pendientes()] == ["uno", "dos"]
    assert recordatorios.reclamar_vencidos(AHORA) == []
    vencidos = recordatorios.reclamar_vencidos(AHORA + timedelta(minutes=10))
    assert [d["texto"] for d in vencidos] == ["uno"]
    assert recordatorios.reclamar_vencidos(AHORA + timedelta(minutes=10)) == []  # no avisa dos veces
    assert recordatorios.borrar("dos") == 1 and recordatorios.pendientes() == []


def test_intents_recordatorios():
    assert parse("Dolores, recordame mañana a las nueve que llame al médico.", False) == \
        Intent("reminder", "mañana a las nueve que llame al médico")
    assert parse("qué recordatorios tengo", False).kind == "reminders_list"
    assert parse("borrá todos los recordatorios", False).kind == "reminders_clear"
    assert parse("recordá que me gusta el mate", False).kind == "chat"  # eso es memoria, no recordatorio


def test_diario_anota_sin_repetir(tmp_path, monkeypatch):
    monkeypatch.setattr(diario, "CHARLAS_DIR", tmp_path / "charlas")
    monkeypatch.setattr(diario, "DIARIO_DIR", tmp_path / "diario")
    diario.registrar_turno("sebas", "hoy estoy cansado", AHORA)
    assert "16:55 Sebastián: hoy estoy cansado" in (tmp_path / "charlas" / "2026-10-04.txt").read_text(encoding="utf-8")
    assert diario.anotar("animo", "cansado pero contento", AHORA)
    assert not diario.anotar("animo", "Cansado pero contento", AHORA)  # el mismo ánimo no se repite
    assert diario.anotar("tema", "el viaje a Mendoza", AHORA)
    assert not diario.anotar("nada", "x", AHORA)
    md = (tmp_path / "diario" / "2026-10-04.md").read_text(encoding="utf-8")
    assert "## Estado de ánimo" in md and "cansado pero contento" in md and "el viaje a Mendoza" in md


def test_aprender_reparte_lo_extraido(tmp_path, monkeypatch):
    monkeypatch.setattr(diario, "CHARLAS_DIR", tmp_path / "charlas")
    monkeypatch.setattr(diario, "DIARIO_DIR", tmp_path / "diario")
    monkeypatch.setattr(global_memory, "PATH", tmp_path / "global.md")
    monkeypatch.setattr(recordatorios, "PATH", tmp_path / "r.json")
    manana = (datetime.now() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    respuesta = (f"dueño: Sebastián tiene un perro que se llama Tango\nanimo: contento\ntema: el perro\n"
                 f"guardar: el cumpleaños de su madre es el 3 de mayo\nrecordar: {manana.isoformat()} | llamar al médico\n"
                 "dueño: Sebastián guarda sus claves en C:/secreto/claves.txt\nbasura sin formato")
    hechos = aprender.parsear(respuesta)
    assert [h[0] for h in hechos] == ["dueño", "animo", "tema", "guardar", "recordar", "dueño"]
    nuevos = aprender.guardar(hechos, ["tienda"])
    assert nuevos >= 5
    memoria = global_memory.render()
    assert "Tango" in memoria and "C:/secreto" not in memoria  # la ruta la rechaza global_memory
    assert [d["texto"] for d in recordatorios.pendientes()] == ["llamar al médico"]
    assert aprender.parsear("NADA") == []


def test_modo_charla_frases():
    assert charla.es_charla_explicito("modo charla") == "on" and charla.es_charla_explicito("charlemos un rato") == "on"
    assert charla.es_charla_explicito("modo trabajo") == "off"
    assert charla.es_solo_orden("modo charla") and not charla.es_solo_orden("charlemos, hoy estoy cansado")


def test_recordatorio_con_cortesia_y_horas_en_palabras():
    assert parse("Me puedes recordar a las dieciocho horas que entre a Discord.", False) == \
        Intent("reminder", "a las dieciocho horas que entre a Discord")
    assert parse("podés avisarme mañana a las nueve que llame a mamá", False).kind == "reminder"
    assert parse("quiero que me recuerdes el viernes a las seis que pague la luz", False).kind == "reminder"
    assert parse("podés recordar que me gusta el mate", False).kind == "chat"  # sin hora ni "me": es memoria
    cuando, que = recordatorios.parsear("a las dieciocho horas que entre a Discord", datetime(2026, 10, 4, 17, 27))
    assert cuando == datetime(2026, 10, 4, 18, 0) and que == "entre a Discord"


def test_recordatorio_repetido_no_se_duplica(tmp_path, monkeypatch):
    monkeypatch.setattr(recordatorios, "PATH", tmp_path / "r.json")
    a = recordatorios.crear(AHORA + timedelta(hours=1), "entrar a Discord")
    b = recordatorios.crear(AHORA + timedelta(hours=1), "Entrar a discord")
    assert a == b and len(recordatorios.pendientes()) == 1


def test_reiniciate_con_muletillas_y_mal_transcrito():
    assert parse("No, reiníciate, Dolores.", False).kind == "restart"  # en modo charla también: los comandos van primero
    assert parse("Iníciate Dolores.", False).kind == "restart"  # así lo oyó la transcripción
    assert parse("no reiniciate", False).kind == "chat"  # un "no" sin coma sigue siendo negación
