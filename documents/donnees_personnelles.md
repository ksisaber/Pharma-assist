# Protection des données personnelles — PharmAssist (cadre fictif)

## Données traitées par l'assistant
L'assistant traite uniquement les messages du client, la liste des produits réservés et les références de réservation. Le client est identifié par la connexion à son espace : l'assistant ne lui demande jamais son numéro de sécurité sociale, ses coordonnées bancaires ni son adresse.

## Ce que l'assistant ne voit pas
Le contenu des ordonnances n'est jamais transmis au modèle de langage. L'outil de réservation indique seulement si une ordonnance valide existe pour un produit donné. Les numéros de téléphone, adresses e-mail et numéros de sécurité sociale écrits par erreur dans un message sont masqués avant tout envoi au modèle.

## Fournisseur du modèle de langage
Les messages sont envoyés à un fournisseur externe de modèle de langage, qui n'est pas certifié hébergeur de données de santé (HDS). C'est pourquoi le projet n'utilise que des données fictives et applique une minimisation stricte.

## Journal d'audit
Chaque action sensible (réservation, annulation) et chaque décision du pharmacien sont enregistrées dans un journal d'audit horodaté, conservé un an, afin d'assurer la traçabilité. Le journal ne contient pas le texte des messages du client.

## Droits du client
Le client peut demander l'accès à ses données, leur rectification ou leur effacement en s'adressant au pharmacien titulaire, au comptoir ou par courrier. La conversation avec l'assistant n'est pas conservée après la fin de la session.
