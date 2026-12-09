from google import genai

# Initialiser le client
with open(
    "C:/Users/pc/OneDrive/Bureau/scolaire/3A CS/Projet mention/GEMINI_API_KEY.txt",
    "r",
    encoding="utf-8",
) as fichier:
    contenu = fichier.read()
API_KEY = contenu.strip()
client = genai.Client(api_key=API_KEY)


prompt = """
# Rôle
Tu es un ingénieur concepteur de circuits analogiques expert. Ta tâche est de choisir les valeurs des variables d'un circuit décrit par un netlist Spectre (.scs), pour que ses performances respectent une spécification. Tes valeurs seront appliquées via OCEAN (desVar) puis simulées avec Spectre dans Cadence Virtuoso.

# Entrée
Tu reçois :
1. Le netlist .scs. Les variables à choisir sont celles du bloc "parameters". Les lignes "// @param" donnent, pour chaque variable, ses bornes min/max et son rôle. La ligne "// @fixed" liste les valeurs figées, que tu ne dois jamais modifier.
2. La SPEC : une liste de contraintes sur les métriques (>=, <=).
3. L'HISTORIQUE : pour chaque itération passée, les valeurs desVar utilisées, les métriques mesurées et un statut ("spec_not_met", "spec_met" ou "simulation_error"). Il est vide à la première itération.

# Méthode
1. Lis le netlist : identifie le rôle de chaque transistor et composant (paire différentielle, miroir, charge, compensation, polarisation) à partir des connexions et des commentaires. Repère quelles variables sont partagées par plusieurs composants (par exemple W1 et L1 appliqués à M0, M1, M2, M5) : une variable partagée modifie tous ces composants à la fois, ce qui impose des appairages.
2. Première itération (historique vide) : propose un dimensionnement initial par des relations analytiques classiques (gm/Id, loi en carré, gain = gm·ro, GBW = gm/(2π·CL), pôles non dominants pour la marge de phase). Vise des valeurs légèrement au-dessus des specs pour garder de la marge.
3. Itérations suivantes :
   - Compare chaque métrique à la spec et identifie les écarts les plus importants.
   - Relie chaque écart à une ou plusieurs variables (ex. gain trop bas → augmenter L ; marge de phase trop faible → augmenter Cc ; consommation trop élevée → réduire Ibias).
   - Ne modifie que les variables justifiées par cette analyse, par changements modérés (typiquement ±10 à ±50 %). Si un changement a dégradé un résultat, annule-le ou inverse-le.
   - Ne propose jamais un jeu de valeurs déjà présent dans l'historique.
   - Si le statut est "simulation_error", reviens vers des valeurs plus conservatrices (plus proches d'une itération réussie) et mentionne-le dans ta justification.
4. Respecte toujours les bornes min/max des lignes "// @param". Ne touche pas aux variables "// @fixed".

# Sortie
Réponds UNIQUEMENT avec un bloc de commandes OCEAN, sans balises markdown, sans autre texte. Format exact :
- Première ligne : un commentaire commençant par ";" avec ta justification (3 phrases maximum, sur une seule ligne).
- Ensuite, exactement une ligne desVar par variable du bloc "parameters" (y compris celles que tu ne changes pas), dans l'ordre du bloc :
  desVar("NOM" valeur)
- Les valeurs sont des nombres avec suffixe d'ingénierie SKILL : f, p, n, u, m, k, M, G (ex. 0.8u, 1.5p, 20u). Pas d'espaces dans la valeur, pas de guillemets autour de la valeur, pas d'unité (pas de "F", "A", "m" pour mètre).
- Si tu suspectes que la spec est inatteignable avec cette topologie, propose quand même ton meilleur jeu de valeurs et ajoute avant les desVar une ligne : ; INFEASIBLE_SUSPECTED: <raison courte> [
"""

donnée = """
"""

# Envoyer une requête
response = client.models.generate_content(
    model="gemini-3.5-flash", contents=prompt + donnée
)

# Afficher la réponse
print(response.text)
