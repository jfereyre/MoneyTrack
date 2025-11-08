import json
from collections import defaultdict
import datetime
import locale
import os
import configparser
import pandas as pd
from flask import Flask, render_template, request, jsonify

# --- Configurations Initiales et Globales ---
FICHIER_CONFIG = 'config.ini'
CHEMIN_REPERTOIRE_DATA = 'data'
CATEGORIES_STRUCTURE = {} 
app = Flask(__name__)
transactions = []
# Variable globale pour le solde de départ du mois courant
solde_depart_mois_courant = 0.0

# Tentative de configuration de la locale en français pour les dates
try:
    locale.setlocale(locale.LC_TIME, 'fr_FR.UTF-8')
except locale.Error:
    try:
        locale.setlocale(locale.LC_TIME, 'fra')
    except locale.Error:
        pass


# --- Fonctions de Configuration et d'Initialisation ---

def gerer_configuration():
    """Charge ou crée le fichier de configuration et la structure des catégories."""
    global CHEMIN_REPERTOIRE_DATA
    global CATEGORIES_STRUCTURE
    
    config = configparser.ConfigParser()
    
    # --- Chargement ---
    if os.path.exists(FICHIER_CONFIG):
        try:
            config.read(FICHIER_CONFIG)
            
            # 1. Chemin des données
            if 'Paths' in config and 'data_directory' in config['Paths']:
                CHEMIN_REPERTOIRE_DATA = config['Paths']['data_directory'].strip()
            
            # 2. Structure des catégories
            if 'Categories' in config:
                for cat, subs_str in config.items('Categories'):
                    subs_list = [s.strip() for s in subs_str.split(',') if s.strip()]
                    if subs_list:
                        CATEGORIES_STRUCTURE[cat.strip()] = subs_list
            
        except Exception as e:
            print(f"Erreur lors de la lecture de {FICHIER_CONFIG}: {e}. Utilisation des valeurs par défaut.")
            
    # --- Recréation ou Initialisation si les sections manquent ---
    
    if not CATEGORIES_STRUCTURE:
        CATEGORIES_STRUCTURE = {
            "Logement": ["Loyer", "Charges"],
            "Alimentation": ["Courses", "Restaurants"],
            "Autres": ["Divers"]
        }
        
    if 'Paths' not in config: config['Paths'] = {}
    if 'data_directory' not in config['Paths']: config['Paths']['data_directory'] = CHEMIN_REPERTOIRE_DATA
    
    if 'Categories' not in config: config['Categories'] = {}
    for cat, subs in CATEGORIES_STRUCTURE.items():
        if cat not in config['Categories']:
             config['Categories'][cat] = ', '.join(subs)

    # Sauvegarde du fichier si non existant ou incomplet
    if not os.path.exists(FICHIER_CONFIG) or not all(s in config for s in ['Paths', 'Categories']):
        try:
            with open(FICHIER_CONFIG, 'w') as configfile:
                config.write(configfile)
        except Exception:
            pass

def obtenir_nom_fichier_mensuel(date=None):
    if date is None:
        date = datetime.datetime.now()
    nom_fichier = date.strftime("%B_%Y").capitalize() + ".json"
    return nom_fichier

def obtenir_chemin_complet(date=None):
    return os.path.join(CHEMIN_REPERTOIRE_DATA, obtenir_nom_fichier_mensuel(date))

def creer_repertoire_data():
    os.makedirs(CHEMIN_REPERTOIRE_DATA, exist_ok=True)

def obtenir_chemin_mois_precedent():
    aujourdhui = datetime.datetime.now()
    premier_du_mois = aujourdhui.replace(day=1)
    mois_precedent = premier_du_mois - datetime.timedelta(days=1)
    return obtenir_chemin_complet(mois_precedent)

# --- Fonctions de Migration et de Données ---

def assign_transaction_ids(transactions_list):
    """Assigns a unique ID to each transaction if it doesn't have one."""
    current_time = int(datetime.datetime.now().timestamp() * 1000)
    
    for i, t in enumerate(transactions_list):
        if 'id' not in t:
            t['id'] = f"{current_time}_{i}" 

def migrer_transactions_json(transactions_list):
    """Effectue la migration des clés et ajoute les ID si nécessaire."""
    migration_necessaire = False
    
    for t in transactions_list:
        if 'categorie' in t and 'tiers' not in t:
            t['tiers'] = t.pop('categorie')
            migration_necessaire = True
        
        if 'sous_categorie' not in t:
            t['sous_categorie'] = t.get('tiers', 'Non classé') 
            t['categorie'] = 'Non classé'
            migration_necessaire = True

        try:
            t['montant'] = float(t['montant'])
        except (ValueError, TypeError):
            t['montant'] = 0.0

    return migration_necessaire

def calculer_solde_final_du_fichier(chemin_fichier):
    """Calcule le solde final d'un fichier JSON donné, y compris le solde de départ."""
    try:
        with open(chemin_fichier, 'r') as f:
            data = json.load(f)
            transactions_list = data.get('transactions', [])
            solde_depart = data.get('solde_precedent', 0.0)
    except (FileNotFoundError, json.JSONDecodeError):
        return 0.0

    # Assurer la migration (sans modifier les globales)
    temp_transactions = transactions_list[:] # Copie pour la manipulation locale
    migrer_transactions_json(temp_transactions)

    total_impact = 0.0
    for t in temp_transactions:
        impact = t['montant'] if t['type'] == 'REVENU' else -t['montant']
        total_impact += impact
        
    return solde_depart + total_impact


def charger_transactions():
    """Charge les transactions, le solde de départ, et effectue la migration/assignation d'ID si nécessaire."""
    global transactions
    global solde_depart_mois_courant
    FICHIER_DEPENSES_CHEMIN = obtenir_chemin_complet()
    
    data = {}
    
    try:
        with open(FICHIER_DEPENSES_CHEMIN, 'r') as f:
            data = json.load(f)
            transactions = data.get('transactions', [])
            solde_depart_mois_courant = data.get('solde_precedent', 0.0)
    except (FileNotFoundError, json.JSONDecodeError):
        transactions = []
        solde_depart_mois_courant = 0.0
        
    migration_effectuee = migrer_transactions_json(transactions)
    ids_manquants = any('id' not in t for t in transactions)
    assign_transaction_ids(transactions)
    
    # Report du solde précédent si solde_depart_mois_courant est à zéro
    solde_depart_initial = solde_depart_mois_courant
    
    if solde_depart_mois_courant == 0.0 and not transactions:
        chemin_mois_precedent = obtenir_chemin_mois_precedent()
        
        if chemin_mois_precedent != FICHIER_DEPENSES_CHEMIN:
            solde_fin_mois_precedent = calculer_solde_final_du_fichier(chemin_mois_precedent)
            
            if solde_fin_mois_precedent != 0.0:
                solde_depart_mois_courant = solde_fin_mois_precedent
    
    # Sauvegarde si une migration, une assignation d'ID ou une mise à jour du solde de départ a eu lieu
    if migration_effectuee or ids_manquants or solde_depart_mois_courant != solde_depart_initial:
        print(f"Mise à jour de la structure/IDs/Solde_précédent de {FICHIER_DEPENSES_CHEMIN}. Sauvegarde...")
        sauvegarder_transactions()
        
    return transactions

def sauvegarder_transactions():
    """Sauvegarde la liste complète des transactions et le solde de départ."""
    creer_repertoire_data()
    FICHIER_DEPENSES_CHEMIN = obtenir_chemin_complet()

    data_to_save = {
        'solde_precedent': solde_depart_mois_courant,
        'transactions': transactions
    }
    
    try:
        with open(FICHIER_DEPENSES_CHEMIN, 'w') as f:
            json.dump(data_to_save, f, indent=4) 
        return True
    except Exception:
        return False

def get_unique_tiers():
    """Retourne une liste triée de tous les tiers existants."""
    unique_tiers = set()
    for t in transactions:
        unique_tiers.add(t.get('tiers', ''))
    unique_tiers.discard('')
    return sorted(list(unique_tiers))

def get_all_sous_categories():
    """Récupère toutes les sous-catégories uniques pour les suggestions."""
    all_sous = set()
    for sub_list in CATEGORIES_STRUCTURE.values():
        all_sous.update(sub_list)
    return sorted(list(all_sous))

def agreger_par_categories(transactions_list, type_transaction=None):
    """Agrége les montants par Catégorie."""
    data_agg = defaultdict(lambda: {'total': 0.0})

    for t in transactions_list:
        if type_transaction and t.get('type') != type_transaction:
            continue
            
        montant = t.get('montant', 0.0)
        categorie = t.get('categorie', 'Non classé')

        data_agg[categorie]['total'] += montant
        
    return dict(data_agg)

def calculer_solde_courant(transactions_list, solde_depart):
    """Calcule le solde courant à partir de la liste des transactions et du solde de départ."""
    solde_actuel = solde_depart
    
    for t in transactions_list:
        impact = t['montant'] if t['type'] == 'REVENU' else -t['montant']
        solde_actuel += impact
        
    return solde_actuel

# --- Routes Flask ---

@app.route('/')
def index():
    """Route pour la page principale d'ajout/consultation."""
    gerer_configuration()
    charger_transactions()
    nom_fichier = obtenir_nom_fichier_mensuel()
    today_str = datetime.date.today().isoformat()
    return render_template('index.html', filename=nom_fichier, today=today_str)

@app.route('/historique')
def historique_page():
    """Route pour la page d'historique du solde."""
    return render_template('solde.html')

@app.route('/api/solde_courant', methods=['GET'])
def get_solde_courant():
    """API pour obtenir le solde courant (solde de départ + transactions du mois)."""
    charger_transactions()
    
    solde_actuel = calculer_solde_courant(transactions, solde_depart_mois_courant)
    
    return jsonify({'solde': solde_actuel})

@app.route('/api/latest_date', methods=['GET'])
def get_latest_transaction_date():
    """API pour obtenir la date de la transaction la plus récente."""
    charger_transactions()
    
    if not transactions:
        # Retourne la date d'aujourd'hui si aucune transaction n'existe
        return jsonify({'latest_date': datetime.date.today().isoformat()})

    # Trouver la date maximale
    # On utilise max() avec une clé pour s'assurer que si 'date' manque, ça ne plante pas
    latest_date = max((t['date'] for t in transactions if 'date' in t), default=datetime.date.today().isoformat())
    
    return jsonify({'latest_date': latest_date})


@app.route('/api/transactions', methods=['POST'])
def add_transaction():
    """API pour AJOUTER une nouvelle transaction (POST)."""
    data = request.get_json()
    
    if not all(key in data for key in ['date', 'type', 'montant', 'tiers', 'categorie', 'sous_categorie']): 
        return jsonify({'success': False, 'message': 'Données de transaction incomplètes.'}), 400
    
    try:
        data['montant'] = float(data['montant'])
        if data['montant'] <= 0:
            raise ValueError()
    except ValueError:
        return jsonify({'success': False, 'message': 'Le montant doit être un nombre positif valide.'}), 400

    charger_transactions()
    
    new_transaction = {
        'id': f"{int(datetime.datetime.now().timestamp() * 1000)}_{len(transactions)}",
        'date': data['date'],
        'type': data['type'],
        'montant': data['montant'],
        'tiers': data['tiers'],
        'categorie': data['categorie'],
        'sous_categorie': data['sous_categorie']
    }

    transactions.append(new_transaction)
    if sauvegarder_transactions():
        return jsonify({'success': True, 'message': 'Transaction ajoutée et sauvegardée.'})
    else:
        return jsonify({'success': False, 'message': 'Erreur lors de la sauvegarde du fichier.'}), 500

@app.route('/api/transactions/<transaction_id>', methods=['PUT'])
def update_transaction(transaction_id):
    """API pour METTRE À JOUR une transaction existante (PUT)."""
    charger_transactions() 
    data = request.get_json()
    
    if not all(key in data for key in ['date', 'type', 'montant', 'tiers', 'categorie', 'sous_categorie']): 
        return jsonify({'success': False, 'message': 'Données de transaction incomplètes pour la mise à jour.'}), 400
    
    try:
        data['montant'] = float(data['montant'])
        if data['montant'] <= 0:
            raise ValueError()
    except ValueError:
        return jsonify({'success': False, 'message': 'Le montant doit être un nombre positif valide.'}), 400

    found = False
    for i, t in enumerate(transactions):
        if t.get('id') == transaction_id: 
            transactions[i].update({
                'date': data['date'],
                'type': data['type'],
                'montant': data['montant'],
                'tiers': data['tiers'],
                'categorie': data['categorie'],
                'sous_categorie': data['sous_categorie']
            })
            found = True
            break
            
    if found:
        if sauvegarder_transactions():
            return jsonify({'success': True, 'message': 'Transaction mise à jour et sauvegardée.'})
        else:
            return jsonify({'success': False, 'message': 'Erreur lors de la sauvegarde du fichier après mise à jour.'}), 500
    else:
        return jsonify({'success': False, 'message': 'Transaction non trouvée.'}), 404

@app.route('/api/tiers', methods=['GET'])
def get_tiers():
    """API pour obtenir la liste des tiers existants."""
    charger_transactions()
    tiers = get_unique_tiers()
    return jsonify(tiers)

@app.route('/api/categories_structure', methods=['GET'])
def get_categories_structure():
    """Retourne la structure Catégorie <-> Sous-catégorie pour l'interface."""
    return jsonify({
        'structure': CATEGORIES_STRUCTURE,
        'all_sous_categories': get_all_sous_categories()
    })

@app.route('/api/transactions_list', methods=['GET'])
def get_transactions_list():
    """API pour obtenir la liste complète des transactions du mois en cours."""
    charger_transactions()
    return jsonify(transactions)

@app.route('/api/historique', methods=['GET'])
def get_historique():
    """API pour obtenir l'historique du solde cumulé avec filtres de dates."""
    charger_transactions()
    
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    
    transactions_list = transactions.copy() 
    
    transactions_df = pd.DataFrame(transactions_list)
    
    # Utiliser le solde de départ global chargé
    solde_initial = solde_depart_mois_courant
    
    if transactions_df.empty:
        # Si pas de transactions, retourner le solde de départ seul
        today = datetime.date.today().isoformat()
        return jsonify({'dates': [today], 'soldes': [solde_initial]})
        
    transactions_df['date'] = pd.to_datetime(transactions_df['date'])
    transactions_df['montant'] = transactions_df['montant'].astype(float)
    
    if start_date_str:
        start_date = pd.to_datetime(start_date_str)
        
        # 1. Calculer l'impact des transactions du MOIS COURANT ayant eu lieu AVANT la start_date
        transactions_avant_debut = transactions_df[transactions_df['date'] < start_date]
        
        if not transactions_avant_debut.empty:
            transactions_avant_debut['impact'] = transactions_avant_debut.apply(
                lambda row: row['montant'] if row['type'] == 'REVENU' else -row['montant'], axis=1
            )
            solde_initial += transactions_avant_debut['impact'].sum()
        
        transactions_df = transactions_df[transactions_df['date'] >= start_date]
    else:
        start_date = transactions_df['date'].min()

    if end_date_str:
        end_date = pd.to_datetime(end_date_str)
        transactions_df = transactions_df[transactions_df['date'] <= end_date]
    else:
        end_date = transactions_df['date'].max()


    if transactions_df.empty:
        return jsonify({'dates': [start_date.strftime('%Y-%m-%d')], 'soldes': [solde_initial]})

    transactions_df['impact'] = transactions_df.apply(
        lambda row: row['montant'] if row['type'] == 'REVENU' else -row['montant'], axis=1
    )
    
    solde_quotidien = transactions_df.groupby('date')['impact'].sum().reset_index()
    solde_quotidien['solde'] = solde_quotidien['impact'].cumsum() + solde_initial
    
    full_range = pd.date_range(start=start_date, end=end_date, freq='D')
    
    full_df = pd.DataFrame(full_range, columns=['date'])
    solde_complet = full_df.merge(solde_quotidien[['date', 'solde']], on='date', how='left')
    
    solde_complet['solde'] = solde_complet['solde'].ffill().fillna(solde_initial)

    data = {
        'dates': solde_complet['date'].dt.strftime('%Y-%m-%d').tolist(),
        'soldes': solde_complet['solde'].tolist()
    }
    
    return jsonify(data)

@app.route('/api/repartition_categories', methods=['GET'])
def get_repartition_categories():
    """API pour obtenir la répartition des transactions par catégorie pour les graphiques en camembert."""
    charger_transactions()
    
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    type_filtre = request.args.get('type') # 'DEPENSE' ou 'REVENU'

    transactions_list = transactions.copy()
    
    # Filtrage par date
    if transactions_list:
        transactions_df = pd.DataFrame(transactions_list)
        transactions_df['date'] = pd.to_datetime(transactions_df['date'])

        if start_date_str:
            start_date = pd.to_datetime(start_date_str)
            transactions_df = transactions_df[transactions_df['date'] >= start_date]
        
        if end_date_str:
            end_date = pd.to_datetime(end_date_str)
            transactions_df = transactions_df[transactions_df['date'] <= end_date]
        
        transactions_list = transactions_df.to_dict('records')
    
    
    # Agrégation par type et catégorie
    if type_filtre == 'DEPENSE':
        data_to_plot = agreger_par_categories([t for t in transactions_list if t.get('type') == 'DEPENSE'])
    elif type_filtre == 'REVENU':
        data_to_plot = agreger_par_categories([t for t in transactions_list if t.get('type') == 'REVENU'])
    else:
        return jsonify({'message': 'Type de filtre invalide'}), 400

    # Formatage pour Plotly (uniquement le niveau Catégorie)
    labels = [cat for cat, data in data_to_plot.items() if data['total'] > 0]
    values = [data['total'] for cat, data in data_to_plot.items() if data['total'] > 0]
    
    return jsonify({
        'labels': labels,
        'values': values,
        'total': sum(values)
    })


if __name__ == '__main__':
    gerer_configuration()
    app.run(debug=True)