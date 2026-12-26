"""Update the archive-derived production shell without changing the age gate."""
import re
import shutil


def install(root, out):
    front = out / "frontend"
    for path in ("src/context/AuthContext.js", "public/robots.txt", "public/sitemap.xml"):
        shutil.copyfile(root / "frontend" / path, front / path)

    page = front / "public/index.html"
    html = page.read_text(encoding="utf-8")
    title = "KinkVault | Gay Kink &amp; Fetish Photos, Videos and Stories"
    description = ("Explore gay kink and fetish photos, videos and stories on KinkVault. "
                   "Search by tag, save favorites and share your own work. Adults 18+ only.")
    html = re.sub(r"<title>.*?</title>", f"<title>{title}</title>", html)
    for key, value in (("og:title", title), ("twitter:title", title),
                       ("description", description), ("og:description", description),
                       ("twitter:description", description)):
        pattern = rf'(<meta (?:name|property)="{key}" content=")[^"]*"'
        html, count = re.subn(pattern, lambda m: m[1] + value + '"', html)
        if count != 1:
            raise ValueError(f"Unexpected metadata for {key}")
    html = html.replace('<meta property="og:type" content="website" />', '', 1)
    html = html.replace('</head>', '''<meta name="rating" content="adult" />
        <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"WebSite","name":"KinkVault","url":"https://kinkvault.online/","isFamilyFriendly":false}
        </script>
    </head>''')
    page.write_text(html, encoding="utf-8")
