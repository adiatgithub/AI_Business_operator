"""Synthetic smoke benchmark. These examples are separate from training."""
from intent import classify

examples = {
    "sales": ["Can we arrange a product demo?", "Send your pricing please",
              "We need a quote for 10 users", "Book a consultation next week",
              "Is there a free trial?", "Can you automate our pipeline?",
              "I would like to purchase licenses", "Schedule a sales call"],
    "support": ["Password reset is failing", "I need an invoice copy",
                "Why was my payment declined?", "Please fix the login error",
                "My dashboard is frozen", "Cancel my plan", "Account locked again",
                "The app has a bug"],
    "other": ["Is there a job opening?", "Do you take interns?",
              "Can I send my resume?", "Try our SEO services",
              "Cheap backlinks available", "I am a student", "Where is the office located?",
              "Any internship opportunities?"]
}

if __name__ == "__main__":
    correct = total = uncertain = 0
    for label, rows in examples.items():
        for row in rows:
            result = classify(row)
            total += 1
            correct += result == label
            uncertain += result == "uncertain"
            if result != label:
                print(row, label, "=>", result)
    print(f"{correct}/{total} correct ({correct/total:.1%}), {uncertain} uncertain")
