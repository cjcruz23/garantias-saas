import streamlit as st
import streamlit.components.v1 as components
from supabase import create_client, Client
from datetime import date, timedelta
import uuid
import urllib.parse
import qrcode
import base64
import secrets
from io import BytesIO
from PIL import Image, ImageDraw

# --- CONFIGURACIÓN DE PÁGINA ---
st.set_page_config(page_title="CertiGarantía - Tickets Digitales", page_icon="🛡️", layout="centered")

# --- CONEXIÓN A SUPABASE ---
@st.cache_resource
def init_supabase() -> Client:
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])

@st.cache_resource
def init_supabase_admin() -> Client:
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_SERVICE_KEY"])

supabase = init_supabase()
supabase_admin = init_supabase_admin()

@st.cache_data(max_entries=200)
def generar_qr_bytes(enlace: str) -> bytes:
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(enlace)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()

@st.cache_data(max_entries=200)
def generar_sticker_qr_bytes(enlace: str, nombre_comercio: str, codigo: str, producto: str, vencimiento: str) -> bytes:
    # Generar QR de alta nitidez
    qr = qrcode.QRCode(version=1, box_size=10, border=2)
    qr.add_data(enlace)
    qr.make(fit=True)
    img_qr = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    qr_w, qr_h = img_qr.size

    # Crear lienzo tipo etiqueta/sticker con borde recortable
    ancho = max(qr_w + 80, 380)
    alto = qr_h + 155
    sticker = Image.new("RGB", (ancho, alto), "white")
    draw = ImageDraw.Draw(sticker)

    # Borde exterior del sticker
    draw.rectangle([6, 6, ancho - 7, alto - 7], outline="black", width=3)

    # Encabezado: Nombre del comercio
    titulo_com = nombre_comercio[:32].upper()
    draw.text((ancho // 2, 24), titulo_com, fill="black", anchor="mm")
    draw.text((ancho // 2, 44), "CERTIFICADO DE GARANTÍA", fill="black", anchor="mm")

    # Pegar el QR centrado
    pos_x = (ancho - qr_w) // 2
    sticker.paste(img_qr, (pos_x, 58))

    # Pie de etiqueta: Código, Producto y Vencimiento
    y_base = 58 + qr_h + 14
    draw.text((ancho // 2, y_base), f"TICKET: {codigo}", fill="black", anchor="mm")
    draw.text((ancho // 2, y_base + 22), producto[:34], fill="black", anchor="mm")
    draw.text((ancho // 2, y_base + 44), f"Válido hasta: {vencimiento}", fill="black", anchor="mm")
    draw.text((ancho // 2, y_base + 66), "Escanea para verificar vigencia", fill="gray", anchor="mm")

    buf = BytesIO()
    sticker.save(buf, format="PNG")
    return buf.getvalue()

def lanzar_impresion_sticker(sticker_bytes: bytes):
    b64 = base64.b64encode(sticker_bytes).decode()
    html_print = f"""
    <script>
        const win = window.open('', '_blank', 'width=420,height=580');
        if (win) {{
            win.document.write(`
                <html>
                <head>
                    <title>Imprimir Sticker Garantía</title>
                    <style>
                        @page {{ margin: 0; }}
                        body {{
                            margin: 0;
                            padding: 8px;
                            display: flex;
                            justify-content: center;
                            align-items: center;
                            background: white;
                        }}
                        img {{
                            width: 100%;
                            max-width: 260px;
                            height: auto;
                        }}
                    </style>
                </head>
                <body>
                    <img src="data:image/png;base64,{b64}" onload="window.print(); setTimeout(() => window.close(), 500);" />
                </body>
                </html>
            `);
            win.document.close();
        }} else {{
            alert("Por favor permite las ventanas emergentes (pop-ups) en tu navegador para imprimir directamente.");
        }}
    </script>
    """
    components.html(html_print, height=0, width=0)

def subir_imagen_storage(archivo, carpeta: str) -> str:
    ext = archivo.name.split(".")[-1]
    file_path = f"{carpeta}/{uuid.uuid4()}.{ext}"
    supabase_admin.storage.from_("evidencias-garantias").upload(
        file_path, archivo.getvalue(), {"content-type": archivo.type}
    )
    return supabase_admin.storage.from_("evidencias-garantias").get_public_url(file_path)

@st.cache_data(ttl=120)
def obtener_comercio_usuario(uid: str):
    res = supabase.table("comercios").select("*").eq("user_id", uid).execute()
    return res.data[0] if res.data else None

def cerrar_sesion_segura():
    try:
        supabase.auth.sign_out()
    except Exception:
        pass
    st.query_params.clear()
    st.session_state.user = None
    st.rerun()

# ==============================================================================
# 1. VISTA PÚBLICA DEL CERTIFICADO (SIN INICIAR SESIÓN)
# ==============================================================================
query_params = st.query_params
codigo_publico = query_params.get("ticket", None)

if codigo_publico:
    res = supabase_admin.table("tickets_garantia").select("*, comercios(*), clientes(nombre_completo, documento)").eq("codigo_ticket", codigo_publico).execute()
    
    if not res.data:
        st.error("❌ Certificado de garantía no encontrado o código inválido.")
        st.stop()
        
    ticket = res.data[0]
    comercio = ticket.get("comercios") or {}
    cliente = ticket.get("clientes") or {}
    
    hoy = date.today()
    fecha_venc = date.fromisoformat(ticket["fecha_vencimiento"])
    dias_restantes = (fecha_venc - hoy).days
    
    estado_actual = ticket["estado"]
    if estado_actual == "Activa" and dias_restantes < 0:
        estado_actual = "Vencida"

    # Logo del comercio centrado (si tiene)
    if comercio.get("logo_url"):
        col_l1, col_l2, col_l3 = st.columns([1.2, 1, 1.2])
        with col_l2:
            st.image(comercio["logo_url"], use_container_width=True)

    st.markdown("<h2 style='text-align: center; margin-bottom: 0;'>🛡️ CERTIFICADO DE GARANTÍA</h2>", unsafe_allow_html=True)
    st.markdown(f"<h4 style='text-align: center; color: #555; margin-top: 5px;'>{comercio['nombre_comercial']}</h4>", unsafe_allow_html=True)
    if comercio.get("nit_rut"):
        st.markdown(f"<p style='text-align: center; font-size: 0.85em; color: gray;'>NIT/RUT: {comercio['nit_rut']}</p>", unsafe_allow_html=True)
    
    st.divider()
    
    if estado_actual == "Activa":
        st.success(f"✅ **GARANTÍA VIGENTE** — Quedan **{dias_restantes} días** (Vence el {fecha_venc.strftime('%d/%m/%Y')})")
    elif estado_actual == "Suspendida por Mora":
        st.warning("⚠️ **GARANTÍA SUSPENDIDA TEMPORALMENTE POR MORA** — Comuníquese con el comercio para normalizar su saldo.")
    elif estado_actual == "Ejecutada":
        st.info("🔧 **GARANTÍA UTILIZADA / CERRADA** — Este certificado ya registró atención técnica.")
    else:
        st.error(f"⛔ **GARANTÍA VENCIDA** — Expiró el {fecha_venc.strftime('%d/%m/%Y')}")

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Titular:**")
        st.write(cliente.get("nombre_completo", "Cliente registrado"))
        if cliente.get("documento"):
            st.caption(f"Doc: {cliente['documento']}")
            
        st.markdown("**Producto / Servicio:**")
        st.write(ticket["producto_servicio"])
        if ticket.get("marca_modelo"):
            st.caption(f"Marca/Modelo: {ticket['marca_modelo']}")
            
    with col2:
        st.markdown("**Código Único:**")
        st.code(ticket["codigo_ticket"])
        
        st.markdown("**Fecha de Compra:**")
        st.write(date.fromisoformat(ticket["fecha_compra"]).strftime("%d/%m/%Y"))
        
        if ticket.get("serial_imei"):
            st.markdown("**Serial / IMEI:**")
            st.write(ticket["serial_imei"])
            
        st.markdown("**Modalidad:**")
        st.write(ticket["modalidad_pago"])

    if ticket.get("observaciones_entrega"):
        st.markdown("**Estado / Observaciones al entregar:**")
        st.info(ticket["observaciones_entrega"])

    if ticket.get("foto_evidencia_url"):
        st.markdown("**Evidencia Fotográfica de Entrega:**")
        st.image(ticket["foto_evidencia_url"], use_container_width=True)

    with st.expander("📜 Ver Términos y Condiciones de la Garantía", expanded=True):
        st.write(comercio["terminos_condiciones"])

    st.divider()
    c_qr, c_btn = st.columns([1, 2])
    url_actual = f"{st.secrets['APP_URL']}/?ticket={ticket['codigo_ticket']}"
    with c_qr:
        st.image(generar_qr_bytes(url_actual), caption="Código de Verificación", width=130)
        sticker_pub = generar_sticker_qr_bytes(
            url_actual,
            comercio["nombre_comercial"],
            ticket["codigo_ticket"],
            ticket["producto_servicio"],
            fecha_venc.strftime("%d/%m/%Y")
        )
        if st.button("🖨️ Imprimir Sticker", key="print_pub"):
            lanzar_impresion_sticker(sticker_pub)
        st.download_button(
            "🏷️ Descargar PNG",
            data=sticker_pub,
            file_name=f"Sticker_{ticket['codigo_ticket']}.png",
            mime="image/png",
            key="dl_pub"
        )
    with c_btn:
        st.markdown("### ¿Necesitas soporte?")
        st.write("Si el producto presenta fallas cubiertas por la garantía, contáctanos directamente:")
        msg_soporte = urllib.parse.quote(f"Hola {comercio['nombre_comercial']}, solicito soporte por garantía para mi ticket *{ticket['codigo_ticket']}* ({ticket['producto_servicio']}).")
        tel_limpio = "".join(filter(str.isdigit, comercio["telefono_whatsapp"]))
        st.link_button("📲 Contactar Soporte por WhatsApp", f"https://wa.me/{tel_limpio}?text={msg_soporte}", type="primary")
        
    st.stop()


# ==============================================================================
# 2. PANTALLA ÚNICA DE INICIO DE SESIÓN (CON PERSISTENCIA ANTE F5)
# ==============================================================================
if "user" not in st.session_state:
    st.session_state.user = None

if st.session_state.user is None and "rt" in st.query_params:
    rt_val = str(st.query_params["rt"]).strip()
    if rt_val:
        try:
            refreshed = supabase.auth.refresh_session(rt_val)
            if refreshed and refreshed.user and refreshed.session:
                st.session_state.user = refreshed.user
                st.query_params["rt"] = refreshed.session.refresh_token
        except Exception:
            st.query_params.clear()

if not st.session_state.user:
    st.title("🛡️ CertiGarantía SaaS")
    st.subheader("Acceso a Plataforma de Garantías Digitales")
    
    with st.form("form_login"):
        email = st.text_input("Correo electrónico")
        password = st.text_input("Contraseña", type="password")
        if st.form_submit_button("Ingresar", type="primary"):
            try:
                auth_res = supabase.auth.sign_in_with_password({"email": email.strip(), "password": password})
                st.session_state.user = auth_res.user
                if auth_res.session and auth_res.session.refresh_token:
                    st.query_params["rt"] = auth_res.session.refresh_token
                st.rerun()
            except Exception as e:
                st.error(f"❌ Error al ingresar: {e}")
    st.stop()


# ==============================================================================
# 3. PANEL EXCLUSIVO DEL SUPER ADMINISTRADOR (CREAR Y GESTIONAR COMERCIOS)
# ==============================================================================
if st.session_state.user.email.lower() == st.secrets["SUPER_ADMIN_EMAIL"].lower():
    col_sa1, col_sa2 = st.columns([3, 1])
    with col_sa1:
        st.title("👑 Panel Super Administrador")
        st.caption("Gestión centralizada de comercios y suscripciones")
    with col_sa2:
        if st.button("Cerrar Sesión"):
            cerrar_sesion_segura()

    tab_crear, tab_lista = st.tabs(["➕ Crear Nuevo Comercio", "🏢 Comercios Registrados"])
    
    with tab_crear:
        st.subheader("Dar de Alta a un Nuevo Negocio")
        with st.form("form_crear_comercio", clear_on_submit=True):
            st.markdown("**Credenciales de Acceso del Comercio**")
            c_email = st.text_input("Correo electrónico de acceso *")
            c_pass = st.text_input("Contraseña inicial (mín. 6 caracteres) *", type="password")
            
            st.markdown("**Datos del Negocio y Marca**")
            c_nombre = st.text_input("Nombre Comercial *", placeholder="Ej: Electrodomésticos del Caribe")
            c_nit = st.text_input("NIT o RUT (Opcional)")
            c_wa = st.text_input("WhatsApp de Soporte (ej: 573001234567) *", value="57")
            c_logo = st.file_uploader("🖼️ Logo del Comercio (PNG o JPG - Opcional)", type=["png", "jpg", "jpeg"])
            c_term = st.text_area("Términos y Condiciones iniciales", value="La garantía cubre únicamente defectos de fabricación. No cubre daños causados por golpes, humedad, intervención de terceros o fluctuaciones de voltaje. En ventas a crédito, la garantía requiere estar al día en los pagos.")
            
            if st.form_submit_button("🚀 Crear Comercio y Activar Cuenta", type="primary"):
                if not c_email or len(c_pass) < 6 or not c_nombre or len(c_wa) < 10:
                    st.error("Verifica que el correo, la contraseña (mín. 6 caracteres), el nombre comercial y el WhatsApp estén completos.")
                else:
                    try:
                        with st.spinner("Creando comercio y subiendo logo..."):
                            nuevo_usuario = supabase_admin.auth.admin.create_user({
                                "email": c_email.strip(),
                                "password": c_pass,
                                "email_confirm": True
                            })
                            nuevo_uid = nuevo_usuario.user.id
                            
                            logo_subido_url = None
                            if c_logo:
                                logo_subido_url = subir_imagen_storage(c_logo, "logos-comercios")
                            
                            supabase_admin.table("comercios").insert({
                                "user_id": nuevo_uid,
                                "nombre_comercial": c_nombre.strip(),
                                "nit_rut": c_nit.strip(),
                                "telefono_whatsapp": c_wa.strip(),
                                "terminos_condiciones": c_term,
                                "logo_url": logo_subido_url,
                                "activo": True
                            }).execute()
                            
                            st.success(f"✅ Comercio **{c_nombre}** creado con éxito. Ya puede ingresar con `{c_email}`.")
                    except Exception as e:
                        st.error(f"Error al crear el comercio: {e}")

    with tab_lista:
        st.subheader("Listado y Edición de Comercios")
        comercios_res = supabase_admin.table("comercios").select("*").order("created_at", desc=True).execute()
        if not comercios_res.data:
            st.info("Aún no has creado ningún comercio.")
        else:
            for com in comercios_res.data:
                with st.container(border=True):
                    cc0, cc1, cc2, cc3 = st.columns([0.8, 2.2, 1.3, 1])
                    with cc0:
                        if com.get("logo_url"):
                            st.image(com["logo_url"], width=60)
                        else:
                            st.markdown("🏢")
                    with cc1:
                        st.markdown(f"**{com['nombre_comercial']}**")
                        st.caption(f"NIT: {com.get('nit_rut') or 'N/A'} | WhatsApp: {com['telefono_whatsapp']}")
                    with cc2:
                        estado_str = "🟢 Activo" if com.get("activo", True) else "🔴 Suspendido"
                        st.write(f"Estado: **{estado_str}**")
                    with cc3:
                        nuevo_est = not com.get("activo", True)
                        btn_label = "Suspender" if com.get("activo", True) else "Activar"
                        if st.button(btn_label, key=f"toggle_{com['id']}"):
                            supabase_admin.table("comercios").update({"activo": nuevo_est}).eq("id", com["id"]).execute()
                            obtener_comercio_usuario.clear()
                            st.rerun()

                    # Desplegable para editar cualquier dato, logo o clave del comercio
                    with st.expander("✏️ Editar Datos, Logo o Contraseña"):
                        with st.form(f"edit_sa_{com['id']}"):
                            if com.get("logo_url"):
                                st.image(com["logo_url"], caption="Logo actual", width=110)
                            
                            ed_nombre = st.text_input("Nombre Comercial *", value=com["nombre_comercial"])
                            ed_nit = st.text_input("NIT o RUT", value=com.get("nit_rut") or "")
                            ed_wa = st.text_input("WhatsApp de Soporte *", value=com["telefono_whatsapp"])
                            ed_logo = st.file_uploader("🖼️ Subir o Reemplazar Logo (PNG/JPG)", type=["png", "jpg", "jpeg"], key=f"logo_sa_{com['id']}")
                            ed_term = st.text_area("Términos y Condiciones", value=com["terminos_condiciones"], height=120)
                            ed_pass = st.text_input("Nueva contraseña para este comercio (dejar en blanco si no desea cambiarla)", type="password")
                            
                            if st.form_submit_button("💾 Guardar Cambios", type="primary"):
                                if not ed_nombre or len(ed_wa) < 10:
                                    st.error("El nombre comercial y un WhatsApp válido son obligatorios.")
                                elif ed_pass and len(ed_pass) < 6:
                                    st.error("Si vas a cambiar la contraseña, debe tener al menos 6 caracteres.")
                                else:
                                    try:
                                        with st.spinner("Actualizando información del comercio..."):
                                            datos_act = {
                                                "nombre_comercial": ed_nombre.strip(),
                                                "nit_rut": ed_nit.strip(),
                                                "telefono_whatsapp": ed_wa.strip(),
                                                "terminos_condiciones": ed_term
                                            }
                                            if ed_logo:
                                                datos_act["logo_url"] = subir_imagen_storage(ed_logo, "logos-comercios")
                                            
                                            supabase_admin.table("comercios").update(datos_act).eq("id", com["id"]).execute()
                                            obtener_comercio_usuario.clear()
                                            
                                            if ed_pass:
                                                supabase_admin.auth.admin.update_user_by_id(com["user_id"], {"password": ed_pass})
                                            
                                            st.success("✅ Comercio actualizado correctamente.")
                                            st.rerun()
                                    except Exception as e:
                                        st.error(f"Error al actualizar comercio: {e}")
    st.stop()


# ==============================================================================
# 4. PANEL PRIVADO DEL COMERCIO (SOLO OPERACIÓN Y CAMBIO DE CONTRASEÑA)
# ==============================================================================
user_id = st.session_state.user.id
comercio_actual = obtener_comercio_usuario(user_id)

if not comercio_actual:
    st.error("⚠️ Este usuario no tiene un comercio asignado. Contacte al administrador de la plataforma.")
    if st.button("Cerrar Sesión"):
        cerrar_sesion_segura()
    st.stop()

if not comercio_actual.get("activo", True):
    st.error("⛔ La suscripción de este comercio se encuentra suspendida temporalmente. Comuníquese con soporte administrativo.")
    if st.button("Cerrar Sesión"):
        cerrar_sesion_segura()
    st.stop()

comercio_id = comercio_actual["id"]

# --- ENCABEZADO DEL COMERCIO ---
col_head0, col_head1, col_head2 = st.columns([0.7, 2.5, 1])
with col_head0:
    if comercio_actual.get("logo_url"):
        st.image(comercio_actual["logo_url"], width=65)
with col_head1:
    st.title(f"{comercio_actual['nombre_comercial']}")
with col_head2:
    if st.button("Cerrar Sesión"):
        cerrar_sesion_segura()

menu = st.tabs(["➕ Emitir Garantía", "📋 Mis Tickets Emitidos", "⚙️ Configuración y Contraseña"])

# ------------------------------------------------------------------------------
# PESTAÑA 1: EMITIR NUEVO TICKET DE GARANTÍA (CON RESETEO AUTOMÁTICO Y FECHA)
# ------------------------------------------------------------------------------
with menu[0]:
    if "ticket_form_key" not in st.session_state:
        st.session_state.ticket_form_key = 0

    st.subheader("Generar Nuevo Certificado Digital")

    # Si se acaba de generar un ticket, mostrar resultado + botón para limpiar e iniciar uno nuevo
    if "ultimo_ticket" in st.session_state and st.session_state.ultimo_ticket:
        ut = st.session_state.ultimo_ticket
        link_ticket = f"{st.secrets['APP_URL']}/?ticket={ut['codigo']}"
        
        with st.container(border=True):
            st.success(f"✅ ¡Certificado **{ut['codigo']}** generado con éxito para **{ut['cliente']}**!")
            
            mensaje_wa = urllib.parse.quote(
                f"Hola *{ut['cliente']}*, gracias por tu compra en *{comercio_actual['nombre_comercial']}*.\n\n"
                f"Aquí tienes tu *Certificado Digital de Garantía* para tu *{ut['producto']}* (válido hasta el {ut['vencimiento']}):\n"
                f"👉 {link_ticket}\n\n"
                f"Guarda este enlace para consultar tu garantía en cualquier momento."
            )
            sticker_nuevo = generar_sticker_qr_bytes(
                link_ticket,
                comercio_actual["nombre_comercial"],
                ut["codigo"],
                ut["producto"],
                ut["vencimiento"]
            )
            col_w1, col_w2, col_w3 = st.columns(3)
            col_w1.link_button("📲 Enviar WhatsApp", f"https://wa.me/{ut['whatsapp']}?text={mensaje_wa}", type="primary", use_container_width=True)
            col_w2.link_button("👁️ Ver Ticket", link_ticket, use_container_width=True)
            if col_w3.button("➕ Nuevo Ticket", use_container_width=True):
                st.session_state.ultimo_ticket = None
                st.session_state.ticket_form_key += 1
                st.rerun()

            col_p1, col_p2 = st.columns(2)
            if col_p1.button("🖨️ Imprimir Sticker QR", key=f"print_new_{ut['codigo']}", use_container_width=True):
                lanzar_impresion_sticker(sticker_nuevo)
            col_p2.download_button(
                "🏷️ Descargar Sticker PNG",
                data=sticker_nuevo,
                file_name=f"Sticker_{ut['codigo']}.png",
                mime="image/png",
                key=f"dl_new_{ut['codigo']}",
                use_container_width=True
            )

    fk = st.session_state.ticket_form_key
    with st.form(f"form_ticket_{fk}", clear_on_submit=True):
        st.markdown("**1. Datos del Cliente**")
        c1, c2, c3 = st.columns([2, 1, 1])
        cli_nombre = c1.text_input("Nombre Completo *", key=f"cli_nom_{fk}")
        cli_doc = c2.text_input("Cédula / NIT", key=f"cli_doc_{fk}")
        cli_wa = c3.text_input("WhatsApp (57...) *", value="57", key=f"cli_wa_{fk}")
        
        st.markdown("**2. Datos del Producto o Servicio**")
        p1, p2 = st.columns(2)
        prod_nombre = p1.text_input("Producto o Servicio *", placeholder="Ej: Lavadora Automática 18kg", key=f"prod_nom_{fk}")
        prod_marca = p2.text_input("Marca y Modelo", placeholder="Ej: Samsung WA18T6260", key=f"prod_mar_{fk}")
        
        p3, p4 = st.columns(2)
        prod_serial = p3.text_input("Serial / IMEI", placeholder="S/N del equipo", key=f"prod_ser_{fk}")
        modalidad = p4.selectbox("Modalidad de Venta", ["Crédito", "Contado"], key=f"mod_{fk}")

        p5, p6 = st.columns(2)
        fecha_compra_input = p5.date_input("Fecha de Compra *", value=date.today(), max_value=date.today(), key=f"f_comp_{fk}")
        dias_gar = p6.selectbox(
            "Tiempo de Garantía",
            [30, 60, 90, 180, 365],
            index=4,
            format_func=lambda x: f"{x} días ({round(x/30)} meses)" if x >= 30 else f"{x} días",
            key=f"dias_{fk}"
        )
        
        obs_entrega = st.text_area("Observaciones / Estado físico al entregar", placeholder="Ej: Se entrega en caja sellada, probado encendido, sin rayones. Incluye mangueras.", key=f"obs_{fk}")
        foto_file = st.file_uploader("📸 Foto de evidencia (Etiqueta de serial o equipo funcionando)", type=["jpg", "jpeg", "png"], key=f"foto_{fk}")
        
        submitted = st.form_submit_button("🚀 Generar Ticket Digital", type="primary")
        
        if submitted:
            if not cli_nombre or len(cli_wa) < 10 or not prod_nombre:
                st.error("Por favor completa los campos obligatorios (*): Nombre del cliente, WhatsApp y Producto.")
            else:
                with st.spinner("Generando certificado y subiendo evidencia..."):
                    cli_insert = supabase.table("clientes").insert({
                        "comercio_id": comercio_id,
                        "nombre_completo": cli_nombre.strip(),
                        "documento": cli_doc.strip(),
                        "telefono_whatsapp": cli_wa.strip()
                    }).execute()
                    cliente_id = cli_insert.data[0]["id"]
                    
                    foto_url = None
                    if foto_file:
                        foto_url = subir_imagen_storage(foto_file, str(comercio_id))
                    
                    codigo = f"GAR-{str(uuid.uuid4())[:6].upper()}"
                    fecha_fin = fecha_compra_input + timedelta(days=dias_gar)
                    
                    supabase.table("tickets_garantia").insert({
                        "codigo_ticket": codigo,
                        "comercio_id": comercio_id,
                        "cliente_id": cliente_id,
                        "producto_servicio": prod_nombre.strip(),
                        "marca_modelo": prod_marca.strip(),
                        "serial_imei": prod_serial.strip(),
                        "modalidad_pago": modalidad,
                        "fecha_compra": fecha_compra_input.isoformat(),
                        "dias_garantia": dias_gar,
                        "fecha_vencimiento": fecha_fin.isoformat(),
                        "observaciones_entrega": obs_entrega,
                        "foto_evidencia_url": foto_url
                    }).execute()
                    
                    st.session_state.ultimo_ticket = {
                        "codigo": codigo,
                        "cliente": cli_nombre.strip(),
                        "whatsapp": "".join(filter(str.isdigit, cli_wa)),
                        "producto": prod_nombre.strip(),
                        "vencimiento": fecha_fin.strftime("%d/%m/%Y")
                    }
                    # Incrementa la llave del formulario para dejar todos los campos en blanco de inmediato
                    st.session_state.ticket_form_key += 1
                    st.rerun()

# ------------------------------------------------------------------------------
# PESTAÑA 2: HISTORIAL Y GESTIÓN DE ESTADOS (OPTIMIZADO + EDICIÓN DE EVIDENCIA)
# ------------------------------------------------------------------------------
with menu[1]:
    st.subheader("Control de Garantías Emitidas")
    filtro = st.text_input("🔍 Buscar por cliente, producto, serial o código de ticket")
    
    # Si hay filtro busca en hasta 200 registros; sin filtro carga los últimos 30 al instante
    limite_consulta = 200 if filtro else 30
    tickets_res = (
        supabase.table("tickets_garantia")
        .select("*, clientes(nombre_completo, telefono_whatsapp, documento)")
        .eq("comercio_id", comercio_id)
        .order("created_at", desc=True)
        .limit(limite_consulta)
        .execute()
    )
    
    if not tickets_res.data:
        st.info("Aún no has emitido ningún ticket de garantía.")
    else:
        if not filtro and len(tickets_res.data) == 30:
            st.caption("Mostrando los 30 certificados más recientes. Usa el buscador superior para localizar emisiones anteriores.")

        if "sticker_activo_id" not in st.session_state:
            st.session_state.sticker_activo_id = None

        for t in tickets_res.data:
            cliente_t = t.get("clientes") or {}
            nombre_cli_t = cliente_t.get("nombre_completo", "Cliente")
            texto_busqueda = f"{t['codigo_ticket']} {t['producto_servicio']} {t.get('serial_imei','')} {nombre_cli_t}".lower()
            if filtro and filtro.lower() not in texto_busqueda:
                continue
                
            with st.container(border=True):
                c1, c2, c3 = st.columns([2, 2, 1.5])
                with c1:
                    st.markdown(f"**{t['codigo_ticket']}** | {t['producto_servicio']}")
                    st.caption(f"Cliente: {nombre_cli_t} | Modalidad: {t['modalidad_pago']}")
                    st.caption(f"Compra: {t['fecha_compra']}" + (f" | Serial: {t['serial_imei']}" if t.get("serial_imei") else ""))
                with c2:
                    st.write(f"Vence: **{t['fecha_vencimiento']}**")
                    nuevo_estado = st.selectbox(
                        "Estado",
                        ["Activa", "Suspendida por Mora", "Ejecutada", "Vencida"],
                        index=["Activa", "Suspendida por Mora", "Ejecutada", "Vencida"].index(t["estado"]),
                        key=f"est_{t['id']}",
                        label_visibility="collapsed"
                    )
                    if nuevo_estado != t["estado"]:
                        supabase.table("tickets_garantia").update({"estado": nuevo_estado}).eq("id", t["id"]).execute()
                        st.toast(f"Estado actualizado a {nuevo_estado}")
                        st.rerun()
                with c3:
                    url_t = f"{st.secrets['APP_URL']}/?ticket={t['codigo_ticket']}"
                    st.link_button("🔗 Abrir Ticket", url_t, use_container_width=True)
                    if st.button("🏷️ Sticker QR", key=f"prep_qr_{t['id']}", use_container_width=True):
                        st.session_state.sticker_activo_id = (
                            None if st.session_state.sticker_activo_id == t["id"] else t["id"]
                        )

                # Genera los bytes del sticker QR únicamente para el ticket seleccionado
                if st.session_state.sticker_activo_id == t["id"]:
                    sticker_hist = generar_sticker_qr_bytes(
                        url_t,
                        comercio_actual["nombre_comercial"],
                        t["codigo_ticket"],
                        t["producto_servicio"],
                        date.fromisoformat(t["fecha_vencimiento"]).strftime("%d/%m/%Y")
                    )
                    col_st1, col_st2 = st.columns(2)
                    if col_st1.button("🖨️ Imprimir QR", key=f"print_hist_{t['id']}", use_container_width=True):
                        lanzar_impresion_sticker(sticker_hist)
                    col_st2.download_button(
                        "⬇️ Descargar PNG",
                        data=sticker_hist,
                        file_name=f"Sticker_{t['codigo_ticket']}.png",
                        mime="image/png",
                        key=f"dl_hist_{t['id']}",
                        use_container_width=True
                    )

                with st.expander("📸 Evidencia Fotográfica y Observaciones"):
                    if t.get("foto_evidencia_url"):
                        st.image(t["foto_evidencia_url"], caption="Evidencia actual del ticket", width=260)
                    else:
                        st.caption("Este ticket aún no tiene foto de evidencia adjunta.")

                    with st.form(f"form_evidencia_{t['id']}"):
                        nueva_obs = st.text_area(
                            "Observaciones / Estado físico al entregar",
                            value=t.get("observaciones_entrega") or "",
                            key=f"obs_edit_{t['id']}"
                        )
                        nueva_foto = st.file_uploader(
                            "Subir o reemplazar foto de evidencia (JPG o PNG)",
                            type=["jpg", "jpeg", "png"],
                            key=f"foto_edit_{t['id']}"
                        )
                        if st.form_submit_button("💾 Guardar Evidencia / Observaciones", type="primary"):
                            if nueva_foto is not None and nueva_foto.size > 5 * 1024 * 1024:
                                st.error("⚠️ La imagen supera el tamaño máximo permitido (5 MB).")
                            else:
                                with st.spinner("Guardando evidencia en el ticket..."):
                                    datos_ticket_up = {
                                        "observaciones_entrega": nueva_obs.strip()
                                    }
                                    if nueva_foto is not None:
                                        datos_ticket_up["foto_evidencia_url"] = subir_imagen_storage(nueva_foto, str(comercio_id))

                                    supabase.table("tickets_garantia").update(datos_ticket_up).eq("id", t["id"]).execute()
                                    st.success("✅ Evidencia y observaciones guardadas correctamente.")
                                    st.rerun()

# ------------------------------------------------------------------------------
# PESTAÑA 3: CONFIGURACIÓN DEL COMERCIO Y CAMBIO DE CONTRASEÑA
# ------------------------------------------------------------------------------
with menu[2]:
    st.subheader("Personalización de tu Marca y Logo")
    if comercio_actual.get("logo_url"):
        st.image(comercio_actual["logo_url"], caption="Logo actual del comercio", width=140)
        
    with st.form("edit_comercio"):
        e_nombre = st.text_input("Nombre Comercial", value=comercio_actual["nombre_comercial"])
        e_nit = st.text_input("NIT / RUT", value=comercio_actual.get("nit_rut") or "")
        e_wa = st.text_input("WhatsApp de Soporte", value=comercio_actual["telefono_whatsapp"])
        e_logo = st.file_uploader("🖼️ Actualizar Logo del Comercio (Opcional)", type=["png", "jpg", "jpeg"])
        e_term = st.text_area("Términos y Condiciones", value=comercio_actual["terminos_condiciones"], height=150)
        if st.form_submit_button("Actualizar Datos del Negocio"):
            datos_update = {
                "nombre_comercial": e_nombre.strip(),
                "nit_rut": e_nit.strip(),
                "telefono_whatsapp": e_wa.strip(),
                "terminos_condiciones": e_term
            }
            if e_logo:
                datos_update["logo_url"] = subir_imagen_storage(e_logo, "logos-comercios")
                
            supabase.table("comercios").update(datos_update).eq("id", comercio_id).execute()
            obtener_comercio_usuario.clear()
            st.success("✅ Datos y marca actualizados.")
            st.rerun()

    st.divider()
    st.subheader("🔐 Cambiar Contraseña de Acceso")
    with st.form("form_cambiar_pass", clear_on_submit=True):
        nueva_pass = st.text_input("Nueva contraseña (mín. 6 caracteres)", type="password")
        confirmar_pass = st.text_input("Confirmar nueva contraseña", type="password")
        if st.form_submit_button("Actualizar Contraseña", type="primary"):
            if len(nueva_pass) < 6:
                st.error("La contraseña debe tener al menos 6 caracteres.")
            elif nueva_pass != confirmar_pass:
                st.error("Las contraseñas no coinciden.")
            else:
                try:
                    supabase.auth.update_user({"password": nueva_pass})
                    st.success("✅ Contraseña actualizada correctamente.")
                except Exception as e:
                    st.error(f"Error al actualizar contraseña: {e}")

    st.divider()
    st.subheader("🔌 Integración API (Conexión con Software de Ventas / POS)")
    st.caption("Usa esta llave privada para emitir certificados automáticamente desde tu sistema de facturación o ventas.")
    st.text_input("Endpoint URL (POST)", value=f"{st.secrets['SUPABASE_URL']}/functions/v1/emitir-garantia", disabled=True)
    st.code(comercio_actual.get("api_key", "Sin API Key asignada"), language="text")
    if st.button("🔄 Regenerar API Key"):
        nueva_api_key = f"cg_live_{secrets.token_hex(20)}"
        supabase_admin.table("comercios").update({"api_key": nueva_api_key}).eq("id", comercio_id).execute()
        obtener_comercio_usuario.clear()
        st.success("✅ Nueva API Key generada. Actualízala en tu software de ventas.")
        st.rerun()